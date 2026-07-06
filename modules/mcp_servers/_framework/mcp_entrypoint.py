"""
MCP Server Entrypoint with FastMCP SSE Transport

This module creates MCP servers that use:
1. The new BaseMCPServer classes for tool implementations
2. FastMCP for SSE transport (required by MCP clients at /mcp)

This bridges the new framework with the SSE transport that clients expect.
"""

import os
import logging
import inspect
from typing import Type, Any, Dict, Callable, List

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations as MCPToolAnnotations
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from modules.mcp_servers._framework.annotations import ToolAnnotations as LFToolAnnotations

logger = logging.getLogger(__name__)


def _build_mcp_tool_annotations(
    lf_annotations: "LFToolAnnotations | None",
    title: "str | None",
) -> "MCPToolAnnotations | None":
    """
    Convert LaborForge ToolAnnotations to the MCP spec ToolAnnotations type.

    MCP spec only defines 5 fields (title, readOnlyHint, destructiveHint,
    idempotentHint, openWorldHint). Extended LaborForge hints (progress,
    estimatedDuration, cacheable, etc.) are surfaced via the `meta` dict
    under a `laborforge` namespace — see _build_tool_meta.

    Returns None when there's nothing to publish.
    """
    if lf_annotations is None and not title:
        return None

    kwargs: Dict[str, Any] = {}
    if title:
        kwargs["title"] = title

    if lf_annotations is not None:
        if lf_annotations.readOnly:
            kwargs["readOnlyHint"] = True
        if lf_annotations.destructive:
            kwargs["destructiveHint"] = True
        if lf_annotations.idempotent:
            kwargs["idempotentHint"] = True
        # openWorldHint: we don't track this directly; leave unset so clients
        # interpret as "unknown". Servers with clearly closed-world tools can
        # opt-in by setting annotations.tags=["closed_world"] later.

    if not kwargs:
        return None

    try:
        return MCPToolAnnotations(**kwargs)
    except Exception as e:
        logger.debug("Failed to build MCP ToolAnnotations: %s", e)
        return None


def _seed_output_model(registered_tool: "Any", output_schema: "Dict[str, Any]") -> None:
    """
    Build a lax Pydantic model from the tool's JSON output schema and assign it
    to `registered_tool.fn_metadata.output_model`.

    Why: FastMCP (mcp==1.27.0) asserts that output_model is set whenever
    output_schema is set, then calls `output_model.model_validate(result)` on
    every tool response. Without this helper, the assertion is bypassed (Python
    runs with -O or the path is reached before the assert) and the .model_validate
    call hits `NoneType`. Setting BOTH sides keeps FastMCP happy and preserves
    the spec-compliant outputSchema advertising.

    We build the model with `extra="allow"` so additional properties from tools
    that decorate responses with debugging metadata (`_structuredContent`,
    `_outputSchema`, etc.) don't trigger ValidationError. Actual correctness
    validation happens earlier, in ToolDefinition.validate_output (jsonschema).
    """
    if not output_schema:
        return
    try:
        from pydantic import BaseModel, ConfigDict

        # Minimal model — the class exists, model_validate(any-dict) succeeds,
        # and downstream model_dump round-trips without losing fields.
        class _LaxOutputModel(BaseModel):
            model_config = ConfigDict(extra="allow")

        registered_tool.fn_metadata.output_model = _LaxOutputModel
    except Exception as e:
        logger.debug("Could not build lax output_model: %s", e)


def _build_tool_meta(
    lf_annotations: "LFToolAnnotations | None",
    ui_resource: "str | None",
    output_schema: "Dict[str, Any] | None",
    approval_required: bool = False,
    approval_tags: "List[str] | None" = None,
    approval_context: "str | None" = None,
    payment_required: bool = False,
    payment_cents: "int | None" = None,
    payment_currency: "str | None" = None,
    payment_description: "str | None" = None,
    payment_basis: "str | None" = None,
    payment_tags: "List[str] | None" = None,
) -> "Dict[str, Any] | None":
    """
    Build the `meta` dict that rides alongside each tool.

    Four kinds of data go here:
    - Official MCP Apps UI convention: {"ui": {"resourceUri": ...}}
    - LaborForge extensions under {"laborforge": {...}}: progress/duration/
      cacheable hints that aren't in the MCP ToolAnnotations spec.
    - LaborForge approval-gate metadata under
      {"laborforge": {"approval": {required, tags, context}}}: read by
      the tool-discovery sync to populate ``mcp_discovered_tools``'s
      approval columns. Without this, the approval gate's decoration
      never makes it across the wire and gated calls bypass the
      ``ApprovalGateService`` entirely.
    - LaborForge pay-gate metadata under
      {"laborforge": {"payment": {required, cents, currency, ...}}}:
      same shape, parallel to the approval block. Read by tool-discovery
      to populate ``mcp_discovered_tools``'s ``payment_*`` columns; the
      ``PaymentGateService`` then routes through those at call time.
      Same failure mode if missing: pay-gated calls would silently
      bypass the gate.
    """
    meta: Dict[str, Any] = {}

    if ui_resource:
        meta["ui"] = {"resourceUri": ui_resource}

    # LaborForge-namespaced extensions for rich hints not in the MCP spec.
    lf_ext: Dict[str, Any] = {}
    if lf_annotations is not None:
        if lf_annotations.progress:
            lf_ext["progress"] = True
        if lf_annotations.confirmationRequired:
            lf_ext["confirmationRequired"] = True
        if lf_annotations.cacheable:
            lf_ext["cacheable"] = True
            if lf_annotations.cacheMaxAge is not None:
                lf_ext["cacheMaxAge"] = lf_annotations.cacheMaxAge
        # Only include estimatedDuration if not the default FAST
        try:
            dur = getattr(lf_annotations.estimatedDuration, "value", None)
        except Exception:
            dur = None
        if dur and dur != "fast":
            lf_ext["estimatedDuration"] = dur
        if lf_annotations.category:
            lf_ext["category"] = lf_annotations.category
        if lf_annotations.tags:
            lf_ext["tags"] = list(lf_annotations.tags)
        if lf_annotations.rateLimit is not None:
            lf_ext["rateLimit"] = lf_annotations.rateLimit
        if lf_annotations.concurrencyLimit is not None:
            lf_ext["concurrencyLimit"] = lf_annotations.concurrencyLimit

    # Approval-gate block — emit if anything's set. Shape mirrors what
    # ``ToolDefinition.to_mcp_format`` produces; ``tool_discovery.py``
    # reads from ``_meta.laborforge.approval.{required,tags,context}``.
    if approval_required or approval_tags or approval_context:
        lf_ext["approval"] = {
            "required": bool(approval_required),
            "tags": list(approval_tags or []),
            "context": approval_context,
        }

    # Pay-gate block — same shape as approval. ``tool_discovery.py``
    # reads from
    # ``_meta.laborforge.payment.{required,cents,currency,description,basis,tags}``.
    if (
        payment_required
        or payment_cents is not None
        or payment_currency
        or payment_description
        or payment_basis
        or payment_tags
    ):
        lf_ext["payment"] = {
            "required": bool(payment_required),
            "cents": payment_cents,
            "currency": payment_currency,
            "description": payment_description,
            "basis": payment_basis,
            "tags": list(payment_tags or []),
        }

    if lf_ext:
        meta["laborforge"] = lf_ext

    # Include output_schema in meta for clients that don't see FastMCP's
    # native output_schema (which is driven by fn_metadata and can't be
    # patched after registration without re-binding the function).
    if output_schema:
        meta["outputSchema"] = output_schema

    return meta or None


def _resolve_health_tool_name(server_instance) -> str:
    """Resolve the registered health tool name for a server instance."""
    tool_definitions = getattr(server_instance, "_tool_definitions", {}) or {}
    if "health_check" in tool_definitions:
        return "health_check"

    health_handler = getattr(server_instance, "_health_check", None)
    for tool_name, tool_def in tool_definitions.items():
        if getattr(tool_def, "handler", None) == health_handler:
            return tool_name

    for suffix in ("_health_check", "_health"):
        candidates = sorted(name for name in tool_definitions.keys() if name.endswith(suffix))
        if candidates:
            return candidates[0]

    return "health_check"


def _safe_int(value: str | None) -> int | None:
    """Safely convert a string to int, returning None on failure."""
    if value is None:
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        logger.warning(f"Invalid integer value in header: {value}")
        return None


class MultiTenantContextMiddleware(BaseHTTPMiddleware):
    """
    Middleware to extract multi-tenant context from HTTP headers
    and inject into MCP request context.
    """

    async def dispatch(self, request: Request, call_next):
        # Extract headers that should be forwarded to MCP context
        ecosystem_id = request.headers.get("X-Ecosystem-ID")
        agent_id = request.headers.get("X-Agent-ID")
        user_id = request.headers.get("X-User-ID")
        conversation_id = request.headers.get("X-Conversation-ID")
        authorization = request.headers.get("Authorization")

        # Store in request state for access in tool handlers
        # Use safe integer conversion to prevent crashes on malformed headers
        request.state.ecosystem_id = _safe_int(ecosystem_id)
        request.state.agent_id = _safe_int(agent_id)
        request.state.user_id = _safe_int(user_id)
        request.state.conversation_id = _safe_int(conversation_id)
        request.state.authorization = authorization

        return await call_next(request)


def extract_context_from_fastmcp(ctx) -> Dict[str, Any]:
    """Extract context from FastMCP Context object."""
    context = {}

    if ctx is None:
        logger.debug("[CONTEXT_EXTRACT] ctx is None")
        return context

    logger.debug(f"[CONTEXT_EXTRACT] ctx type: {type(ctx).__name__}, attrs: {[a for a in dir(ctx) if not a.startswith('__')][:10]}")

    try:
        # Primary path: check _request_context private attribute first (avoids property exception)
        if hasattr(ctx, "_request_context") and ctx._request_context is not None:
            rc = ctx._request_context
            logger.debug(f"[CONTEXT_EXTRACT] Found _request_context: {type(rc).__name__}")
            # RequestContext has a 'request' attribute pointing to the Starlette Request
            if hasattr(rc, "request") and rc.request:
                req = rc.request
                logger.debug(f"[CONTEXT_EXTRACT] Found request: {type(req).__name__}")
                if hasattr(req, "state"):
                    logger.debug(f"[CONTEXT_EXTRACT] request.state attrs: {dir(req.state)}")
                    if hasattr(req.state, "ecosystem_id") and req.state.ecosystem_id:
                        context["ecosystem_id"] = req.state.ecosystem_id
                        logger.debug(f"[CONTEXT_EXTRACT] Got ecosystem_id: {req.state.ecosystem_id}")
                    if hasattr(req.state, "agent_id") and req.state.agent_id:
                        context["agent_id"] = req.state.agent_id
                    if hasattr(req.state, "user_id") and req.state.user_id:
                        context["user_id"] = req.state.user_id
                    if hasattr(req.state, "conversation_id") and req.state.conversation_id:
                        context["conversation_id"] = req.state.conversation_id
                    if hasattr(req.state, "authorization") and req.state.authorization:
                        context["authorization"] = req.state.authorization

        # Tertiary fallback: Try direct _request attribute (some FastMCP versions)
        if not context and hasattr(ctx, "_request") and ctx._request:
            req = ctx._request
            logger.debug(f"[CONTEXT_EXTRACT] Found _request: {type(req).__name__}")
            if hasattr(req, "state"):
                if hasattr(req.state, "ecosystem_id") and req.state.ecosystem_id:
                    context["ecosystem_id"] = req.state.ecosystem_id
                if hasattr(req.state, "agent_id") and req.state.agent_id:
                    context["agent_id"] = req.state.agent_id
                if hasattr(req.state, "user_id") and req.state.user_id:
                    context["user_id"] = req.state.user_id
                if hasattr(req.state, "conversation_id") and req.state.conversation_id:
                    context["conversation_id"] = req.state.conversation_id
                if hasattr(req.state, "authorization") and req.state.authorization:
                    context["authorization"] = req.state.authorization

    except Exception as e:
        logger.warning(f"[CONTEXT_EXTRACT] Error extracting context: {e}")

    logger.debug(f"[CONTEXT_EXTRACT] Final context: {context}")
    return context


def _create_typed_wrapper(
    method: Callable,
    tool_name: str,
    input_schema: Dict[str, Any]
) -> Callable:
    """
    Create a wrapper function with explicit parameters based on the input schema.

    This is critical because FastMCP/mcp library creates pydantic models from function
    signatures. Using **kwargs causes pydantic to add 'kwargs' as a required field,
    which breaks tool execution with 'wrapperArguments kwargs Field required' errors.

    By creating wrappers with explicit parameters matching the tool's input schema,
    we ensure proper pydantic model generation and validation.

    Args:
        method: The actual tool handler method
        tool_name: Name of the tool (for error messages)
        input_schema: JSON Schema describing the tool's input parameters

    Returns:
        An async wrapper function with explicit parameters
    """
    # Extract parameter names and types from schema
    properties = input_schema.get("properties", {})
    required_fields = set(input_schema.get("required", []))

    # Build parameter list for the dynamic function
    param_names = list(properties.keys())

    # Context parameters that are injected from trusted sources (headers, JWT, session)
    # These should NOT be in the schema exposed to LLMs - see CONTEXT_PARAMETERS in constants.py
    from modules.mcp.constants import CONTEXT_PARAMETERS
    context_params = CONTEXT_PARAMETERS

    # Create the wrapper function dynamically using exec
    # This ensures the function has the correct signature for pydantic model generation

    # Build parameter string for function definition
    # IMPORTANT: Python requires required params before optional params
    # Order: required params first, then optional params, then ctx=None at the end
    required_params = [p for p in param_names if p in required_fields]
    optional_params = [p for p in param_names if p not in required_fields]

    param_parts = []
    # Required params first (no default)
    for param_name in required_params:
        param_parts.append(param_name)
    # Optional params next (with default=None)
    for param_name in optional_params:
        param_parts.append(f"{param_name}=None")
    # Context parameters that may be injected from client (ecosystem_id, agent_id, etc.)
    # Add them as optional params so they're captured even if filtered from schema
    # Exclude 'ctx', 'context', '_context' as these are FastMCP-specific and handled separately
    excluded_ctx_params = {'ctx', 'context', '_context'}
    for ctx_param in context_params:
        if ctx_param not in param_names and ctx_param not in excluded_ctx_params:
            param_parts.append(f"{ctx_param}=None")
    # ctx is always last and optional (FastMCP context)
    # IMPORTANT: Must use Context type annotation for FastMCP to recognize it as context param
    param_parts.append("ctx: Context = None")

    params_str = ", ".join(param_parts)

    # Get the actual method signature to know which params it accepts
    method_sig = inspect.signature(method)
    method_params = set(method_sig.parameters.keys()) - {'self'}
    accepts_kwargs = any(
        p.kind == inspect.Parameter.VAR_KEYWORD
        for p in method_sig.parameters.values()
    )

    # Build the locals dict for captured variables
    # Include Context class for type annotation in dynamic function
    from mcp.server.fastmcp import Context
    # RLS helpers — bound once here so the generated exec() scope can reach
    # them without re-importing per call. See _install_rls_listener_for_mcp:
    # the ContextVar we set below is what the after_begin event listener
    # reads to emit `SET LOCAL app.ecosystem_id` at transaction start.
    from modules.database_rls import (
        set_current_ecosystem_id as _rls_set_ecosystem,
        reset_current_ecosystem_id as _rls_reset_ecosystem,
    )

    wrapper_locals = {
        "_method": method,
        "_tool_name": tool_name,
        "_extract_context": extract_context_from_fastmcp,
        "_param_names": param_names,
        "_context_params": context_params,
        "_method_params": method_params,
        "_accepts_kwargs": accepts_kwargs,
        "_logger": logger,
        "_rls_set_ecosystem": _rls_set_ecosystem,
        "_rls_reset_ecosystem": _rls_reset_ecosystem,
        "Context": Context,  # For type annotation
    }

    # Build kwargs collection from explicit params
    kwargs_collection = ", ".join([f"'{p}': {p}" for p in param_names])

    # Build context params collection (these are injected by client but filtered from schema)
    # Exclude FastMCP-specific context params that don't have corresponding function parameters
    usable_context_params = [p for p in context_params if p not in excluded_ctx_params]
    context_kwargs_collection = ", ".join([f"'{p}': {p}" for p in usable_context_params])

    # Generate wrapper function code
    func_code = f'''
async def wrapper({params_str}):
    # Collect explicit params into kwargs dict
    kwargs = {{{kwargs_collection}}}

    # Collect context params passed by client (ecosystem_id, agent_id, etc.)
    # These are filtered from schema but injected by client_manager
    context_kwargs = {{{context_kwargs_collection}}}

    # Merge context kwargs into main kwargs (client-provided context takes priority)
    for k, v in context_kwargs.items():
        if v is not None:
            kwargs[k] = v

    # Remove None values (optional params not provided)
    kwargs = {{k: v for k, v in kwargs.items() if v is not None}}

    # Extract context from FastMCP (headers as fallback)
    fastmcp_context = _extract_context(ctx)

    # Merge FastMCP context into kwargs (only if not already provided by client)
    # Client-provided values take priority over header-extracted values
    for k, v in fastmcp_context.items():
        if k not in kwargs and k in _param_names:
            kwargs[k] = v

    # Expose request-scoped context to legacy MCP servers that still read
    # self.context instead of accepting explicit context parameters.
    bound_instance = getattr(_method, "__self__", None)
    context_payload = dict(fastmcp_context)
    for k, v in kwargs.items():
        if k in _context_params:
            context_payload[k] = v
    context_token = None
    if bound_instance is not None and hasattr(bound_instance, "_push_context"):
        context_token = bound_instance._push_context(context_payload)

    # Log if critical context is missing (debug mode)
    if "ecosystem_id" in _param_names and "ecosystem_id" not in kwargs:
        _logger.debug(f"[CONTEXT_MISSING] Tool {{_tool_name}} expects ecosystem_id but none provided. context_kwargs={{context_kwargs}}, fastmcp_context={{fastmcp_context}}")

    # Bind the RLS ContextVar from the ecosystem_id we just resolved,
    # BEFORE the kwargs filter below. The SQLAlchemy `after_begin` listener
    # installed at container startup reads this var and emits
    # `SET LOCAL app.ecosystem_id` on every new transaction — the WITH CHECK
    # on tenant-scoped tables (retrieval_metrics, agent_memories, etc.)
    # then accepts writes whose row-level ecosystem_id matches.
    # Without this binding, INSERTs fail because the DB session sees a
    # NULL session var and the policy rejects the row.
    #
    # We read from the pre-filter kwargs so tools that don't declare
    # ``ecosystem_id`` in their signature still get the ContextVar set
    # when the header/context provides one — any SessionLocal() their
    # body creates will then scope correctly.
    rls_token = None
    _eco_for_rls = kwargs.get("ecosystem_id") if isinstance(kwargs, dict) else None
    try:
        _eco_for_rls = int(_eco_for_rls) if _eco_for_rls is not None else None
    except (TypeError, ValueError):
        _eco_for_rls = None
    if _eco_for_rls is not None:
        try:
            rls_token = _rls_set_ecosystem(_eco_for_rls)
        except Exception as _rls_err:
            _logger.debug(f"[RLS] Failed to bind ecosystem_id for {{_tool_name}}: {{_rls_err}}")

    # Filter kwargs to only include params the method actually accepts
    # This prevents "unexpected keyword argument" errors
    if not _accepts_kwargs:
        kwargs = {{k: v for k, v in kwargs.items() if k in _method_params}}

    # Call the actual tool method
    try:
        result = await _method(**kwargs)
        return result
    except Exception as e:
        _logger.exception(f"Error in tool {{_tool_name}}: {{e}}")
        return {{"status": "error", "error": str(e)}}
    finally:
        if rls_token is not None:
            try:
                _rls_reset_ecosystem(rls_token)
            except Exception:
                pass
        if context_token is not None and bound_instance is not None:
            bound_instance._pop_context(context_token)
'''

    # Execute the code to create the function
    exec(func_code, wrapper_locals)
    wrapper = wrapper_locals["wrapper"]

    # Set function name for debugging
    wrapper.__name__ = f"{tool_name}_wrapper"
    wrapper.__qualname__ = f"{tool_name}_wrapper"

    return wrapper


# Transport security configuration - allow Docker internal hostnames
# Note: transport_security module was added in MCP 1.10+; make it optional
try:
    from mcp.server.transport_security import TransportSecuritySettings

    TRANSPORT_SECURITY = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[
            # Standard hostnames
            "localhost",
            "127.0.0.1",
            # Docker service names (without ports) - must match server_map keys
            "mcp-admin",
            "mcp-agent-control",
            "mcp-analytics",
            "mcp-browser",
            "mcp-calendar",
            "mcp-campaigns",
            "mcp-claude-code",
            "mcp-collaboration",
            "mcp-communication",
            "mcp-computer-control",
            "mcp-content",
            "mcp-diagnostics",
            "mcp-discovery",
            "mcp-donations",
            "mcp-ecosystem-ui",
            "mcp-ui-compose",
            "mcp-entity-management",
            "mcp-external-skills",
            "mcp-federation",
            "mcp-human-interaction",
            "mcp-import-security",
            "mcp-jobs",
            "mcp-management",
            "mcp-mcp-management",
            "mcp-media",
            "mcp-memory",
            "mcp-ontology",
            "mcp-org-structure",
            "mcp-platform-debug",
            "mcp-projects",
            "mcp-registration",
            "mcp-reports",
            "mcp-scratchpad",
            "mcp-search",
            "mcp-security",
            "mcp-seo",
            "mcp-simulation",
            "mcp-skills",
            "mcp-social",
            "mcp-terminal",
            "mcp-ui-control",
            "mcp-vector",
            "mcp-versioning",
            "mcp-video-editing",
            "mcp-vision",
            "mcp-webmcp-gateway",
            "mcp-platform-gateway",
            "mcp-workflow",
            "mcp-vm-provisioning",
            "mcp-game-sessions",
            # Pool host (PRODUCTION_ARCHITECTURE_REVIEW §3.1): members served
            # at http://mcp-pool-platform:8080/<name>/mcp arrive with the POOL
            # hostname, not their standalone service name. Without this entry
            # every cross-container call to a pooled member is rejected 421
            # Invalid Host by DNS-rebinding protection — tool discovery then
            # records "returned 0 tools" and the instances degrade. (The pool
            # pilot's in-container validation probed as localhost, which is
            # allowlisted, so this never surfaced until instance rows actually
            # carried pool URLs.)
            "mcp-pool-platform",
            # Docker Compose generated full container names (for internal discovery)
            "laborforge-dev-mcp-vm-provisioning-1",
            "laborforge-dev-mcp-import-security-1",
            # Docker service names with port 8080 (all servers now use 8080)
            "mcp-admin:8080",
            "mcp-agent-control:8080",
            "mcp-analytics:8080",
            "mcp-browser:8080",
            "mcp-calendar:8080",
            "mcp-campaigns:8080",
            "mcp-claude-code:8080",
            "mcp-collaboration:8080",
            "mcp-communication:8080",
            "mcp-computer-control:8080",
            "mcp-content:8080",
            "mcp-diagnostics:8080",
            "mcp-discovery:8080",
            "mcp-donations:8080",
            "mcp-ecosystem-ui:8080",
            "mcp-ui-compose:8080",
            "mcp-entity-management:8080",
            "mcp-external-skills:8080",
            "mcp-federation:8080",
            "mcp-human-interaction:8080",
            "mcp-import-security:8080",
            "mcp-jobs:8080",
            "mcp-management:8080",
            "mcp-mcp-management:8080",
            "mcp-media:8080",
            "mcp-memory:8080",
            "mcp-ontology:8080",
            "mcp-org-structure:8080",
            "mcp-platform-debug:8080",
            "mcp-projects:8080",
            "mcp-registration:8080",
            "mcp-reports:8080",
            "mcp-scratchpad:8080",
            "mcp-search:8080",
            "mcp-security:8080",
            "mcp-seo:8080",
            "mcp-simulation:8080",
            "mcp-skills:8080",
            "mcp-social:8080",
            "mcp-terminal:8080",
            "mcp-ui-control:8080",
            "mcp-vector:8080",
            "mcp-versioning:8080",
            "mcp-video-editing:8080",
            "mcp-vision:8080",
            "mcp-webmcp-gateway:8080",
            "mcp-platform-gateway:8080",
            "mcp-workflow:8080",
            "mcp-vm-provisioning:8080",
            "mcp-game-sessions:8080",
            "mcp-pool-platform:8080",
            "laborforge-dev-mcp-vm-provisioning-1:8080",
            "laborforge-dev-mcp-import-security-1:8080",
        ]
    )
    HAS_TRANSPORT_SECURITY = True
except ImportError:
    # MCP version < 1.10 doesn't have transport_security
    TRANSPORT_SECURITY = None
    HAS_TRANSPORT_SECURITY = False
    logger.debug("MCP transport_security not available, skipping DNS rebinding protection")


def _create_resource_wrapper(
    method: Callable,
    resource_name: str,
    is_template: bool,
    uri_template_params: "list[str] | None" = None,
    mime_type: str = "application/json",
) -> Callable:
    """
    Create a wrapper for a resource handler that:
    - Extracts multi-tenant context from FastMCP Context (ecosystem_id, etc.)
    - For templates, passes URI template params through as-is
    - Serializes the return value to match the declared mime_type
      (JSON-dumps dict/list; passes str/bytes through)

    FastMCP wants a function whose signature matches the template params
    (for templates) or is parameterless (for fixed URIs). Context is picked
    up via a Context-typed kwarg at the end.
    """
    import json as _json
    from mcp.server.fastmcp import Context

    from modules.mcp.constants import CONTEXT_PARAMETERS
    context_params = CONTEXT_PARAMETERS

    method_sig = inspect.signature(method)
    method_params = {p for p in method_sig.parameters if p != "self"}
    accepts_kwargs = any(
        p.kind == inspect.Parameter.VAR_KEYWORD
        for p in method_sig.parameters.values()
    )

    # Build explicit template params first (required by FastMCP template matching)
    template_params = list(uri_template_params or [])
    param_parts = list(template_params)
    param_parts.append("ctx: Context = None")
    params_str = ", ".join(param_parts)

    # Serializer for the result.
    def _serialize(result: Any) -> Any:
        if isinstance(result, (bytes, bytearray)):
            return bytes(result)
        if isinstance(result, str):
            return result
        # dict/list/None/int/float → JSON
        return _json.dumps(result, default=str)

    wrapper_locals = {
        "_method": method,
        "_resource_name": resource_name,
        "_extract_context": extract_context_from_fastmcp,
        "_context_params": context_params,
        "_method_params": method_params,
        "_accepts_kwargs": accepts_kwargs,
        "_logger": logger,
        "_serialize": _serialize,
        "_template_params": template_params,
        "Context": Context,
    }

    template_kwargs_collection = ", ".join(f"'{p}': {p}" for p in template_params)

    func_code = f'''
async def resource_wrapper({params_str}):
    kwargs = {{{template_kwargs_collection}}}

    # Pull multi-tenant context from FastMCP request (headers)
    fastmcp_context = _extract_context(ctx)
    for k, v in fastmcp_context.items():
        if v is not None and (k in _method_params or _accepts_kwargs):
            kwargs[k] = v

    # Filter to method's actual accepted kwargs unless it takes **kwargs
    if not _accepts_kwargs:
        kwargs = {{k: v for k, v in kwargs.items() if k in _method_params}}

    # Push context for legacy servers that read self.context
    bound_instance = getattr(_method, "__self__", None)
    context_token = None
    if bound_instance is not None and hasattr(bound_instance, "_push_context"):
        context_token = bound_instance._push_context(fastmcp_context)

    try:
        result = await _method(**kwargs)
        return _serialize(result)
    except Exception as e:
        _logger.exception(f"Error in resource {{_resource_name}}: {{e}}")
        raise
    finally:
        if context_token is not None and bound_instance is not None:
            bound_instance._pop_context(context_token)
'''

    exec(func_code, wrapper_locals)
    wrapper = wrapper_locals["resource_wrapper"]
    wrapper.__name__ = f"{resource_name}_resource_wrapper"
    wrapper.__qualname__ = wrapper.__name__
    return wrapper


def _extract_uri_template_params(uri_template: str) -> list:
    """Extract {param} placeholders from an RFC 6570-ish URI template."""
    import re
    return re.findall(r"\{[+#./;?&]?([a-zA-Z_][a-zA-Z_0-9]*)\}", uri_template)


def _register_resources_with_fastmcp(mcp: FastMCP, server_instance) -> int:
    """
    Register every @mcp_resource on the server with FastMCP's resource manager.
    Returns the count registered.
    """
    resource_defs = getattr(server_instance, "get_resource_definitions", lambda: [])()
    if not resource_defs:
        return 0

    from mcp.server.fastmcp.resources import FunctionResource

    count = 0
    for rdef in resource_defs:
        try:
            if rdef.is_template:
                params = _extract_uri_template_params(rdef.uri_template or "")
                wrapper = _create_resource_wrapper(
                    rdef.handler,
                    rdef.name,
                    is_template=True,
                    uri_template_params=params,
                    mime_type=rdef.mime_type,
                )
                mcp._resource_manager.add_template(
                    fn=wrapper,
                    uri_template=rdef.uri_template,
                    name=rdef.name,
                    title=rdef.title,
                    description=rdef.description,
                    mime_type=rdef.mime_type,
                    meta=rdef.meta,
                )
            else:
                wrapper = _create_resource_wrapper(
                    rdef.handler,
                    rdef.name,
                    is_template=False,
                    mime_type=rdef.mime_type,
                )
                resource = FunctionResource.from_function(
                    fn=wrapper,
                    uri=rdef.uri,
                    name=rdef.name,
                    title=rdef.title,
                    description=rdef.description,
                    mime_type=rdef.mime_type,
                    meta=rdef.meta,
                )
                mcp._resource_manager.add_resource(resource)
            count += 1
        except Exception as e:
            logger.warning(
                "Failed to register resource %s (uri=%s template=%s): %s",
                rdef.name, rdef.uri, rdef.uri_template, e,
            )

    return count


def create_fastmcp_server(server_class: Type, server_name: str) -> FastMCP:
    """
    Create a FastMCP server that delegates to a BaseMCPServer class.

    Args:
        server_class: The BaseMCPServer subclass
        server_name: Human-readable server name

    Returns:
        FastMCP instance with all tools registered
    """
    # Create FastMCP instance
    fastmcp_kwargs = {
        "name": server_name,
        "stateless_http": True,
    }
    # Only add transport_security if MCP version supports it
    if HAS_TRANSPORT_SECURITY and TRANSPORT_SECURITY is not None:
        fastmcp_kwargs["transport_security"] = TRANSPORT_SECURITY

    mcp = FastMCP(**fastmcp_kwargs)

    # Create the server instance
    server_instance = server_class({})

    # Register each tool from the server class
    for tool_name, tool_def_obj in server_instance._tool_definitions.items():
        tool_desc = tool_def_obj.description or ""

        # Get the input schema from the ToolDefinition
        input_schema = tool_def_obj.input_schema or {"type": "object", "properties": {}, "required": []}

        # Get the tool handler from the ToolDefinition
        method = tool_def_obj.handler
        if not method:
            logger.warning(f"Tool {tool_name} has no handler implementation")
            continue

        # Create a wrapper function with explicit parameters based on input schema.
        # This is critical because FastMCP creates pydantic models from function signatures.
        # Using **kwargs causes pydantic to add 'kwargs' as a required field, which breaks
        # tool execution with 'wrapperArguments kwargs Field required' errors.
        wrapper = _create_typed_wrapper(method, tool_name, input_schema)

        # Register with FastMCP - the wrapper now has explicit params matching the schema,
        # so FastMCP can correctly generate the pydantic model for validation.
        registered_tool = mcp._tool_manager.add_tool(
            wrapper,
            name=tool_name,
            description=tool_desc
        )

        # Still patch the parameters schema to ensure it matches exactly what we expect
        # (in case FastMCP's inference differs slightly from our schema)
        if registered_tool and input_schema:
            registered_tool.parameters = input_schema

        # Wire MCP 2025-11-25 metadata (title, annotations, icons, meta) onto
        # the FastMCP Tool object so clients see them via tools/list.
        # FastMCP's Tool class has native fields for all of these.
        if registered_tool:
            try:
                # Title
                tool_title = getattr(tool_def_obj, "title", None)
                if tool_title:
                    registered_tool.title = tool_title

                # Annotations (MCP spec: title/readOnlyHint/destructiveHint/
                # idempotentHint/openWorldHint). Build from our extended
                # LaborForge ToolAnnotations dataclass.
                lf_annotations = getattr(tool_def_obj, "annotations", None)
                mcp_annotations = _build_mcp_tool_annotations(lf_annotations, tool_title)
                if mcp_annotations is not None:
                    registered_tool.annotations = mcp_annotations

                # Icons — list[Icon]. Our ToolDefinition.icons is List[str] URIs.
                # Pass through if the underlying model accepts str-coerced entries;
                # otherwise skip silently to avoid breaking registration.
                tool_icons = getattr(tool_def_obj, "icons", None)
                if tool_icons:
                    try:
                        registered_tool.icons = tool_icons
                    except Exception as icon_err:
                        logger.debug("Could not set icons for tool %s: %s", tool_name, icon_err)

                # Meta dict — MCP Apps UI resource + LaborForge extension hints +
                # approval-gate metadata + output_schema mirror (for clients
                # that don't resolve FastMCP's fn_metadata-backed output_schema
                # cached_property).
                ui_resource = getattr(tool_def_obj, "ui_resource", None)
                output_schema = getattr(tool_def_obj, "output_schema", None)
                approval_required = getattr(tool_def_obj, "approval_required", False)
                approval_tags = getattr(tool_def_obj, "approval_tags", None)
                approval_context = getattr(tool_def_obj, "approval_context", None)
                # Pay-gate fields — same wire shape as approval. Without
                # threading these through, the discovery sync at
                # tool_discovery.py reads ``_meta.laborforge.payment`` as
                # missing and writes ``payment_required=False`` for every
                # tool the decorator flagged — silently bypassing the
                # PaymentGateService at runtime (same failure mode as
                # PR #464 fixed for approval).
                payment_required = getattr(tool_def_obj, "payment_required", False)
                payment_cents = getattr(tool_def_obj, "payment_cents", None)
                payment_currency = getattr(tool_def_obj, "payment_currency", None)
                payment_description = getattr(tool_def_obj, "payment_description", None)
                payment_basis = getattr(tool_def_obj, "payment_basis", None)
                payment_tags = getattr(tool_def_obj, "payment_tags", None)
                meta = _build_tool_meta(
                    lf_annotations,
                    ui_resource,
                    output_schema,
                    approval_required=approval_required,
                    approval_tags=approval_tags,
                    approval_context=approval_context,
                    payment_required=payment_required,
                    payment_cents=payment_cents,
                    payment_currency=payment_currency,
                    payment_description=payment_description,
                    payment_basis=payment_basis,
                    payment_tags=payment_tags,
                )
                if meta:
                    registered_tool.meta = meta

                # Seed fn_metadata.output_schema so FastMCP's cached_property
                # yields the right value on first access. This is the
                # spec-compliant way to expose outputSchema.
                #
                # FastMCP (mcp==1.27.0) requires output_model ALONGSIDE
                # output_schema — otherwise the call path hits
                # `self.output_model.model_validate(result)` with
                # output_model == None, raising
                # "'NoneType' object has no attribute 'model_validate'".
                # We set both: schema for the metadata/meta advertising, and
                # a compatible Pydantic model created from the schema so the
                # validator has something to call.
                if output_schema and hasattr(registered_tool, "fn_metadata"):
                    try:
                        registered_tool.fn_metadata.output_schema = output_schema
                        # Build a lax Pydantic model from the JSON schema so
                        # FastMCP's validator has a target. We DON'T want to
                        # enforce tight validation at this layer (validation
                        # is already done by ToolDefinition.validate_output
                        # using jsonschema); this model exists only to satisfy
                        # FastMCP's assertion.
                        _seed_output_model(registered_tool, output_schema)
                    except Exception as os_err:
                        logger.debug(
                            "Could not seed fn_metadata.output_schema for tool %s: %s",
                            tool_name, os_err
                        )
            except Exception as meta_err:
                # Metadata wiring must never break tool registration.
                logger.warning(
                    "Failed to wire MCP metadata for tool %s: %s",
                    tool_name, meta_err
                )

    # Register MCP resources (Phase 2). Safe no-op if the server has none.
    try:
        resource_count = _register_resources_with_fastmcp(mcp, server_instance)
        if resource_count:
            logger.info(
                "Registered %d MCP resources on server %s",
                resource_count, server_name,
            )
    except Exception as e:
        logger.warning("Failed to register MCP resources for %s: %s", server_name, e)

    # Add health endpoint
    @mcp.custom_route("/health", methods=["GET"])
    async def health_endpoint(request):
        from starlette.responses import JSONResponse
        # LIVENESS probe (the Docker healthcheck uses this for restart decisions):
        # return immediately WITHOUT routing through server_instance.call_tool().
        # call_tool runs the full tool-execution machinery (context init,
        # permission checks, audit) — that path isn't ready during the ~37s
        # server init, and under load the blocked event loop makes it time out,
        # which marked the container unhealthy and cycled it forever (2026-06-14:
        # mcp-search 918 restarts, mcp-agent-control 841). A liveness probe only
        # needs to confirm the HTTP server / event loop is accepting requests; a
        # genuinely hung process still fails (no response at all). Pass ?deep=1
        # for the full health_check tool result (diagnostics, not the probe).
        if request.query_params.get("deep") in ("1", "true", "yes"):
            try:
                health_result = await server_instance.call_tool(_resolve_health_tool_name(server_instance))
                return JSONResponse(health_result)
            except Exception as e:
                return JSONResponse({"status": "unhealthy", "error": str(e)})
        return JSONResponse({"status": "ok"})

    # Server Card at /.well-known/mcp.json (MCP 2026 roadmap alignment).
    # Lets clients inspect capabilities before initiating a session — part
    # of the transport-evolution track moving toward stateless Streamable HTTP.
    # See https://blog.modelcontextprotocol.io/posts/2025-12-19-mcp-transport-future/
    @mcp.custom_route("/.well-known/mcp.json", methods=["GET"])
    async def server_card(request):
        from starlette.responses import JSONResponse
        try:
            tool_count = len(getattr(server_instance, "_tool_definitions", {}) or {})
            resource_defs = getattr(server_instance, "get_resource_definitions", lambda: [])()
            resource_count = len(resource_defs)
            has_resources = resource_count > 0

            card = {
                "name": server_name,
                "version": getattr(server_instance, "SERVER_VERSION", "0.1.0"),
                "description": getattr(
                    server_instance, "SERVER_DESCRIPTION",
                    "LaborForge MCP server",
                ),
                "primitives": {
                    "tools": tool_count > 0,
                    "resources": has_resources,
                    "prompts": False,  # reserved — prompt work is concurrent
                    "logging": True,
                },
                "capabilities": {
                    "tools": {"listChanged": True},
                    "resources": {
                        "listChanged": True,
                        "subscribe": False,  # not yet implemented at protocol level
                    },
                },
                "auth": {
                    # LaborForge internal: JWT bearer + X-Ecosystem-ID tenancy.
                    # OAuth 2.1 migration is tracked for a later cycle.
                    "schemes": ["bearer", "internal-jwt"],
                    "tenancy_header": "X-Ecosystem-ID",
                },
                "transports": ["streamable-http", "sse"],
                "tool_count": tool_count,
                "resource_count": resource_count,
                # Signals readiness for the upcoming stateless Streamable HTTP
                # transport (capabilities per request, no init handshake).
                # LaborForge already extracts tenancy from per-request headers,
                # so we're positioned for the migration when the SEP lands.
                "primitives_per_request": True,
            }
            return JSONResponse(card)
        except Exception as e:
            return JSONResponse(
                {"error": f"failed to build server card: {e}"},
                status_code=500,
            )

    return mcp


# Module-level so tooling (pool-consistency tests, compose validators) can
# enumerate valid server names without importing any server module.
SERVER_MAP = {
        "admin": ("modules.mcp_servers.admin.server", "AdminServer"),
        "agent_control": ("modules.mcp_servers.agent_control.server", "AgentControlServer"),
        "analytics": ("modules.mcp_servers.analytics.server", "AnalyticsServer"),
        "calendar": ("modules.mcp_servers.calendar.server", "CalendarServer"),
        "campaigns": ("modules.mcp_servers.campaigns.server", "CampaignsServer"),
        "collaboration": ("modules.mcp_servers.collaboration.server", "CollaborationServer"),
        "communication": ("modules.mcp_servers.communication.server", "CommunicationServer"),
        "content": ("modules.mcp_servers.content.server", "ContentServer"),
        "diagnostics": ("modules.mcp_servers.diagnostics.server", "DiagnosticsServer"),
        "discovery": ("modules.mcp_servers.discovery.server", "DiscoveryServer"),
        "donations": ("modules.mcp_servers.donations.server", "DonationsServer"),
        "federation": ("modules.mcp_servers.federation.server", "FederationServer"),
        "human_interaction": ("modules.mcp_servers.human_interaction.server", "HumanInteractionServer"),
        "import_security": ("modules.mcp_servers.import_security.server", "ImportSecurityServer"),
        "media": ("modules.mcp_servers.media.server", "MediaServer"),
        "memory": ("modules.mcp_servers.memory.server", "MemoryServer"),
        "ontology": ("modules.mcp_servers.ontology.server", "OntologyServer"),
        "org_structure": ("modules.mcp_servers.org_structure.server", "OrgStructureServer"),
        "projects": ("modules.mcp_servers.projects.server", "ProjectsServer"),
        "search": ("modules.mcp_servers.search.server", "SearchServer"),
        "security": ("modules.mcp_servers.security.server", "SecurityServer"),
        "seo": ("modules.mcp_servers.seo.server", "SEOServer"),
        "skills": ("modules.mcp_servers.skills.server", "SkillsServer"),
        "social": ("modules.mcp_servers.social.server", "SocialServer"),
        "terminal": ("modules.mcp_servers.terminal.server", "TerminalServer"),
        "vector": ("modules.mcp_servers.vector.server", "VectorServer"),
        "versioning": ("modules.mcp_servers.versioning.server", "VersioningServer"),
        "external_skills": ("modules.mcp_servers.external_skills.server", "ExternalSkillsServer"),
        "jobs": ("modules.mcp_servers.jobs.server", "JobsServer"),
        "vision": ("modules.mcp_servers.vision.server", "VisionServer"),
        "workflow": ("modules.mcp_servers.workflow.server", "WorkflowServer"),
        "registration": ("modules.mcp_servers.registration.server", "RegistrationServer"),
        "reports": ("modules.mcp_servers.reports.server", "ReportsServer"),
        "claude_code": ("modules.mcp_servers.claude_code.server", "ClaudeCodeServer"),
        # The cross-ecosystem aggregator server. Historically called
        # "webmcp_gateway" — that name collided with the W3C WebMCP
        # browser-side spec and has been replaced by "platform_gateway".
        # Old key kept as an alias for one release cycle; DB rows and
        # docker service names are migrated in the Phase 6 rename.
        "platform_gateway": ("modules.mcp_servers.platform_gateway.server", "PlatformGatewayServer"),
        "webmcp_gateway": ("modules.mcp_servers.platform_gateway.server", "PlatformGatewayServer"),
        "platform-debug": ("modules.mcp_servers.platform_debug.server", "PlatformDebugServer"),
        "platform_debug": ("modules.mcp_servers.platform_debug.server", "PlatformDebugServer"),
        "ui_control": ("modules.mcp_servers.ui_control.server", "UIControlServer"),
        "simulation": ("modules.mcp_servers.simulation.server", "SimulationServer"),
        "browser": ("modules.mcp_servers.browser.server", "BrowserServer"),
        "mcp_management": ("modules.mcp_servers.mcp_management.server", "MCPManagementServer"),
        "computer_control": ("modules.mcp_servers.computer_control.server", "ComputerControlServer"),
        "vm_provisioning": ("modules.mcp_servers.vm_provisioning.server", "VMProvisioningServer"),
        "entity_management": ("modules.mcp_servers.entity_management.server", "EntityManagementServer"),
        "video_editing": ("modules.mcp_servers.video_editing.server", "VideoEditingServer"),
        "game_sessions": ("modules.mcp_servers.game_sessions.server", "GameSessionsServer"),
        "scratchpad": ("modules.mcp_servers.scratchpad.server", "ScratchpadServer"),
        # Platform tenant UI bridge. CRUDs ui:// HTML/Remote-DOM assets
        # under imports/packages/platform/ecosystems/<slug>/ui-assets/ so
        # tenants can ship + author inline UI artifacts without writing
        # any platform code. URI namespace: ui://ecosystem-ui/<slug>/<name>.
        # See docs/architecture/TENANT_EXTERNAL_INTEGRATION.md.
        "ecosystem-ui": ("modules.mcp_servers.ecosystem_ui.server", "EcosystemUIServer"),
        "ecosystem_ui": ("modules.mcp_servers.ecosystem_ui.server", "EcosystemUIServer"),
        # Component-composer surface. Validates `[card]…[/card]` shortcode
        # markup against the GameTheme component catalog. Agents declaring
        # `ui.compose` pick this up via the component-composer job and
        # learn the catalog from the tool description. Stateless.
        "ui-compose": ("modules.mcp_servers.ui_compose.server", "UIComposeServer"),
        "ui_compose": ("modules.mcp_servers.ui_compose.server", "UIComposeServer"),
        # Phase 1 of the agent-self-integration plan
        # (docs/plans/AGENT_SELF_INTEGRATION_PLAN.md). This PR (#5) ships
        # the read-only introspection tools (list_provider_kinds,
        # describe_provider_kind, list_my_integrations); write tools
        # (propose_install, store_credential, initiate_oauth,
        # bind_self_to_channel, accept_invite, verify_install) land in
        # PRs #6-#11 and are capability-gated via the B-12 enforcement
        # already wired into BaseMCPServer.call_tool.
        "integration_self": (
            "modules.mcp_servers.integration_self.server",
            "IntegrationSelfServer",
        ),
        "integration-self": (
            "modules.mcp_servers.integration_self.server",
            "IntegrationSelfServer",
        ),
    }


def get_server_class(server_name: str):
    """Import and return the server class for the given server name."""
    if server_name not in SERVER_MAP:
        raise ValueError(f"Unknown server: {server_name}. Valid servers: {list(SERVER_MAP.keys())}")

    module_path, class_name = SERVER_MAP[server_name]

    import importlib
    module = importlib.import_module(module_path)
    return getattr(module, class_name)


def _start_credential_cache_subscriber():
    """Start credential cache invalidation subscriber for MCP servers."""
    try:
        from modules.services.credential_preloader import start_cache_invalidation_subscriber
        start_cache_invalidation_subscriber()
        logger.info("Credential cache invalidation subscriber started for MCP server")
    except Exception as e:
        logger.warning(f"Failed to start credential cache subscriber: {e}")


def _start_mcp_notifications_subscriber():
    """
    Start the MCP tools/resources list_changed subscriber on MCP containers.

    Ensures that when tools/list_changed or resources/list_changed fires
    anywhere in the fleet, this MCP process's in-memory tool caches get
    invalidated so subsequent reads are fresh.
    """
    try:
        from modules.mcp.notifications import start_invalidation_subscriber
        start_invalidation_subscriber()
        logger.info("MCP notifications subscriber started")
    except Exception as e:
        logger.warning(f"Failed to start MCP notifications subscriber: {e}")


def _install_rls_listener_for_mcp() -> None:
    """
    Install the SQLAlchemy ``after_begin`` listener so each transaction in
    this MCP container emits ``SET LOCAL app.ecosystem_id = '<id>'`` based
    on the current ContextVar.

    Without this, every INSERT/UPDATE on RLS-protected tables (e.g.
    ``agent_memories``, ``retrieval_metrics``) fails with
    ``new row violates row-level security policy``. API containers install
    this via ``modules/middleware.py:setup_middleware``; MCP containers
    never called into that path, so the listener was absent here until
    this fix.

    The per-request ContextVar is bound by ``_create_typed_wrapper`` below
    for each tool invocation that carries an ``ecosystem_id`` kwarg — MCP
    tools running as tenant-scoped work will see the right session var.
    Cross-tenant MCP work (admin health checks, discovery) should use a
    connection under ``laborforge_admin`` which has BYPASSRLS.
    """
    try:
        from modules.database_rls import install_rls_listener
        install_rls_listener()
        logger.info("RLS after_begin listener installed for MCP container")
    except Exception as e:
        logger.warning(f"Failed to install RLS listener: {e}")


def build_pool_app(server_names):
    """Build ONE ASGI app hosting multiple MCP servers, each mounted at
    ``/<name>`` (so a server's MCP endpoint is ``/<name>/mcp`` and its health
    route is ``/<name>/health``).

    This is the pooled topology from the production architecture review
    (§3.1): N near-identical idle containers collapse into one process. Server
    selection stays config-driven — each package's ``server.yaml``
    ``mcp_connection.url`` points at the pool host + path, and the pool's
    compose service lists its members in ``MCP_SERVERS``.

    Two construction details matter:
    - Starlette ``Mount`` does NOT run mounted apps' lifespans, and FastMCP's
      streamable-HTTP app REQUIRES its lifespan (the session-manager task
      group). The pool lifespan enters every member's lifespan explicitly.
    - ``redirect_slashes`` is disabled on the parent AND members so /mcp vs
      /mcp/ never 307s away the tenant headers (same reason as single mode).

    Unknown server names fail the boot loudly — a pool that silently dropped a
    member would strand that member's seeded instance.
    """
    from contextlib import asynccontextmanager, AsyncExitStack

    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Mount, Route

    sub_apps = []
    for name in server_names:
        server_class = get_server_class(name)
        display_name = f"LaborForge {name.replace('_', ' ').replace('-', ' ').title()}"
        mcp = create_fastmcp_server(server_class, display_name)
        sub_app = mcp.streamable_http_app()
        if hasattr(sub_app, "router") and hasattr(sub_app.router, "redirect_slashes"):
            sub_app.router.redirect_slashes = False
        sub_apps.append((name, sub_app))
        logger.info(f"Pool member mounted: /{name} ({display_name})")

    @asynccontextmanager
    async def pool_lifespan(_app):
        async with AsyncExitStack() as stack:
            for member_name, sub_app in sub_apps:
                await stack.enter_async_context(
                    sub_app.router.lifespan_context(sub_app)
                )
                logger.info(f"Pool member lifespan started: {member_name}")
            yield

    async def pool_health(_request):
        return JSONResponse(
            {"status": "healthy", "pool": [name for name, _ in sub_apps]}
        )

    routes = [Route("/health", pool_health, methods=["GET"])]
    routes.extend(Mount(f"/{name}", app=sub_app) for name, sub_app in sub_apps)

    parent = Starlette(routes=routes, lifespan=pool_lifespan)
    if hasattr(parent, "router") and hasattr(parent.router, "redirect_slashes"):
        parent.router.redirect_slashes = False
    parent.add_middleware(MultiTenantContextMiddleware)
    return parent


def main():
    """Main entrypoint for MCP servers."""
    import uvicorn

    # Pool mode: MCP_SERVERS (comma-separated) hosts multiple servers in one
    # process. Takes precedence over single-server MCP_SERVER when set.
    servers_env = os.environ.get("MCP_SERVERS", "").strip()
    port = int(os.environ.get("MCP_PORT", "8080"))
    log_level = os.environ.get("LOG_LEVEL", "INFO").lower()

    if servers_env:
        server_names = [t for t in (s.strip() for s in servers_env.split(",")) if t]
        logger.info(f"Starting MCP pool {server_names} on port {port}")

        _start_credential_cache_subscriber()
        _start_mcp_notifications_subscriber()
        _install_rls_listener_for_mcp()

        app = build_pool_app(server_names)
        logger.info(f"MCP pool ({len(server_names)} servers) starting on port {port}")
        uvicorn.run(app, host="0.0.0.0", port=port, log_level=log_level)
        return

    # Single-server mode (the historical default).
    server_name = os.environ.get("MCP_SERVER", "workflow")

    logger.info(f"Starting MCP server: {server_name} on port {port}")

    # Start credential cache invalidation subscriber
    # This ensures MCP containers receive cache invalidation events
    _start_credential_cache_subscriber()
    # Start MCP notification subscriber for tools/resources list_changed events
    _start_mcp_notifications_subscriber()
    # Install RLS after_begin listener so tenant-scoped tool DB writes
    # emit `SET LOCAL app.ecosystem_id = '<id>'` and satisfy the
    # WITH CHECK policy on tables like retrieval_metrics / agent_memories.
    _install_rls_listener_for_mcp()

    # Get server class
    try:
        server_class = get_server_class(server_name)
    except Exception as e:
        logger.error(f"Failed to load server class for {server_name}: {e}")
        raise

    # Create FastMCP server
    display_name = f"LaborForge {server_name.replace('_', ' ').title()}"
    mcp = create_fastmcp_server(server_class, display_name)

    # Get the streamable HTTP app (provides /mcp SSE endpoint)
    app = mcp.streamable_http_app()

    # Disable redirect_slashes to prevent 307 redirects that lose headers
    # (e.g., /mcp -> /mcp/ would drop X-Ecosystem-ID, causing context loss)
    if hasattr(app, 'router') and hasattr(app.router, 'redirect_slashes'):
        app.router.redirect_slashes = False

    # Add multi-tenant context middleware
    app.add_middleware(MultiTenantContextMiddleware)

    # Run server
    logger.info(f"MCP server {display_name} starting on port {port}")
    uvicorn.run(app, host="0.0.0.0", port=port, log_level=log_level)


if __name__ == "__main__":
    main()
