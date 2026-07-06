"""
MCP Framework Decorators

Provides the @mcp_tool decorator for registering tool methods with metadata.
Implements MCP 2025-11-25 specification.

References:
- https://modelcontextprotocol.io/specification/2025-11-25/server/tools
"""

import inspect
from typing import Any, Callable, Dict, List, Optional, get_type_hints, Union
from functools import wraps

from modules.mcp_servers._framework.annotations import ToolAnnotations, DurationEstimate


def mcp_tool(
    name: Optional[str] = None,
    description: Optional[str] = None,
    ui_resource: Optional[str] = None,
    action_cost: int = 1,
    include_context: bool = True,
    # MCP 2025-11-25 new parameters
    title: Optional[str] = None,
    output_schema: Optional[Dict[str, Any]] = None,
    icons: Optional[List[str]] = None,
    annotations: Optional[ToolAnnotations] = None,
    input_constraints: Optional[Dict[str, Dict[str, Any]]] = None,
    # Schema-level constraints
    one_of_groups: Optional[List[List[str]]] = None,
    # Convenience annotation shortcuts
    progress: bool = False,
    confirmation_required: bool = False,
    estimated_duration: Optional[DurationEstimate] = None,
    read_only: bool = False,
    destructive: bool = False,
    idempotent: bool = False,
    cacheable: bool = False,
    # Access control (OAuth 2.1 scope requirements)
    required_scopes: Optional[List[str]] = None,
    any_scope: Optional[List[str]] = None,
    public: bool = False,
    # Approval gate (P4 — see modules/services/approval_gate_service.py).
    # ``approval_required=True`` marks the tool as needing an explicit
    # operator (or auto-rule) approval before each call executes.
    # The decorator itself is metadata-only; behavior comes from
    # ``modules.services.approval_gate.gate_tool_call(...)`` which the
    # MCP tool dispatcher calls before invoking the function. Until
    # that dispatcher hook is wired in (deferred follow-up), this flag
    # is purely declarative — operators can flag tools but enforcement
    # happens once the executor reads the metadata.
    approval_required: bool = False,
    approval_context: Optional[str] = None,
    approval_tags: Optional[List[str]] = None,
    # Pay-gate (see modules/services/payment_gate_service.py).
    # Parallel in shape to the approval gate: metadata-only on the
    # decorator, enforced at MCP-dispatch time by
    # ``gate_payment_call(...)``. The dispatcher emits an SSE
    # ``payment_gate`` event the frontend renders as a card showing
    # "this action would have cost X based on Y" — in launch-mode
    # ``payments.placeholder_only=True`` (cascading-config default)
    # the card simply asks the user to acknowledge and the tool
    # proceeds. In Phase 2 the same card will route to Stripe.
    #
    # Tool authors may also call an opt-in inner gate from inside the
    # tool body via the helper exposed on ``MCPContext`` — see
    # ``modules.services.payment_gate_service.gate_payment_call``.
    # Use the inner gate when the tool wants to render a preview
    # before the user commits.
    payment_required: bool = False,
    payment_cents: Optional[int] = None,
    payment_currency: Optional[str] = None,
    payment_description: Optional[str] = None,
    # One of: "tool_cost", "llm_cost", "flat", "dynamic",
    # "decorator_default". Drives the "based on Y" line on the
    # placeholder card. ``decorator_default`` means "use the literal
    # ``payment_cents`` value with no further resolution".
    payment_basis: Optional[str] = None,
    payment_tags: Optional[List[str]] = None,
):
    """
    Decorator to mark a method as an MCP tool.

    Args:
        name: Tool name (defaults to method name without leading underscore)
        description: Tool description (defaults to docstring)
        ui_resource: MCP Apps UI resource URI (e.g., "ui://analytics/dashboard")
        action_cost: Relative cost of this action for agent decision making
        include_context: Whether to include MCPContext in handler signature

        # MCP 2025-11-25 fields
        title: Human-readable display title
        output_schema: JSON Schema for structured response validation
        icons: Icon URIs or names for display
        annotations: Full ToolAnnotations object for behavior hints
        input_constraints: Additional constraints for input properties
            (e.g., {"query": {"minLength": 1, "maxLength": 500}})
        one_of_groups: List of parameter groups where exactly one must be provided
            (e.g., [["image_url", "image_base64"]] means provide exactly one)

        # Convenience shortcuts (merged with annotations if both provided)
        progress: Whether tool reports progress updates
        confirmation_required: Whether to show confirmation dialog
        estimated_duration: Expected execution duration
        read_only: Whether tool only reads data
        destructive: Whether tool has destructive side effects
        idempotent: Whether repeated calls produce same result
        cacheable: Whether results can be cached

        # Access control (OAuth 2.1 scope requirements)
        required_scopes: List of scopes that are ALL required (AND logic)
        any_scope: List of scopes where ANY one is sufficient (OR logic)
        public: If True, tool is accessible without authentication

    Example:
        @mcp_tool(
            name="search",
            title="Web Search",
            description="Search the web for information",
            output_schema={
                "type": "object",
                "properties": {
                    "results": {"type": "array"},
                    "total": {"type": "integer"}
                }
            },
            progress=True,
            estimated_duration=DurationEstimate.MODERATE,
            input_constraints={"query": {"minLength": 1, "maxLength": 500}},
            # Access control: requires content:read scope
            required_scopes=["content:read"],
        )
        async def _search(self, query: str) -> Dict[str, Any]:
            ...

        @mcp_tool(
            name="list_tools",
            description="List available tools",
            public=True,  # No authentication required
        )
        async def _list_tools(self) -> List[Dict[str, Any]]:
            ...

    The decorator extracts:
        - Tool name from decorator arg or method name
        - Description from decorator arg or docstring
        - Input schema from type hints and signature
        - Annotations from explicit args or convenience shortcuts
        - Access control requirements for scope validation

    Raises:
        TypeError: If ``estimated_duration`` or ``annotations`` is supplied
            with the wrong type. Type hints alone don't enforce this at
            runtime, so a raw string like ``estimated_duration="medium"``
            (no matching enum member) would otherwise silently corrupt
            the ``ToolAnnotations`` payload until ``.to_dict()`` fails.
            This check fires at class-body evaluation, i.e. module import.
    """
    _validate_decorator_args(
        estimated_duration=estimated_duration,
        annotations=annotations,
    )

    def decorator(func: Callable) -> Callable:
        # Store metadata on the function
        tool_name = name
        if tool_name is None:
            # Strip leading underscore if present
            tool_name = func.__name__
            if tool_name.startswith("_"):
                tool_name = tool_name[1:]

        tool_description = description
        if tool_description is None:
            tool_description = func.__doc__ or f"Execute {tool_name}"
            # Clean up docstring - take first paragraph
            if tool_description:
                lines = tool_description.strip().split("\n\n")
                tool_description = lines[0].strip()

        # Build annotations from explicit object or convenience shortcuts
        tool_annotations = _build_annotations(
            annotations=annotations,
            progress=progress,
            confirmation_required=confirmation_required,
            estimated_duration=estimated_duration,
            read_only=read_only,
            destructive=destructive,
            idempotent=idempotent,
            cacheable=cacheable,
        )

        func._mcp_tool = True
        func._mcp_name = tool_name
        func._mcp_description = tool_description
        func._mcp_ui_resource = ui_resource
        func._mcp_action_cost = action_cost
        func._mcp_include_context = include_context
        func._mcp_input_schema = _generate_input_schema(func, one_of_groups=one_of_groups)

        # MCP 2025-11-25 fields
        func._mcp_title = title
        func._mcp_output_schema = output_schema
        func._mcp_icons = icons
        func._mcp_annotations = tool_annotations
        func._mcp_input_constraints = input_constraints
        func._mcp_one_of_groups = one_of_groups

        # Access control fields (OAuth 2.1 scope requirements)
        func._mcp_required_scopes = required_scopes or []
        func._mcp_any_scope = any_scope or []
        func._mcp_public = public

        # Approval-gate metadata (P4).
        func._mcp_approval_required = bool(approval_required)
        func._mcp_approval_context = approval_context
        func._mcp_approval_tags = list(approval_tags or [])

        # Pay-gate metadata. Mirrors approval-gate handling — pure
        # metadata on the callable, behavior comes from the service.
        func._mcp_payment_required = bool(payment_required)
        func._mcp_payment_cents = (
            int(payment_cents) if payment_cents is not None else None
        )
        func._mcp_payment_currency = (
            payment_currency.strip().lower()
            if isinstance(payment_currency, str)
            else None
        )
        func._mcp_payment_description = payment_description
        func._mcp_payment_basis = (
            payment_basis.strip().lower()
            if isinstance(payment_basis, str)
            else None
        )
        func._mcp_payment_tags = list(payment_tags or [])

        @wraps(func)
        async def wrapper(*args, **kwargs):
            return await func(*args, **kwargs)

        # Copy metadata to wrapper
        wrapper._mcp_tool = True
        wrapper._mcp_name = tool_name
        wrapper._mcp_description = tool_description
        wrapper._mcp_ui_resource = ui_resource
        wrapper._mcp_action_cost = action_cost
        wrapper._mcp_include_context = include_context
        wrapper._mcp_input_schema = func._mcp_input_schema

        # MCP 2025-11-25 fields
        wrapper._mcp_title = title
        wrapper._mcp_output_schema = output_schema
        wrapper._mcp_icons = icons
        wrapper._mcp_annotations = tool_annotations
        wrapper._mcp_input_constraints = input_constraints
        wrapper._mcp_one_of_groups = one_of_groups

        # Access control fields (OAuth 2.1 scope requirements)
        wrapper._mcp_required_scopes = required_scopes or []
        wrapper._mcp_any_scope = any_scope or []
        wrapper._mcp_public = public

        # Approval-gate metadata (P4) — mirrored onto wrapper so
        # frameworks that introspect the visible callable (not the
        # unwrapped __wrapped__ attribute) still see it.
        wrapper._mcp_approval_required = bool(approval_required)
        wrapper._mcp_approval_context = approval_context
        wrapper._mcp_approval_tags = list(approval_tags or [])

        # Pay-gate metadata — mirrored onto wrapper for same reason
        # the approval-gate metadata is.
        wrapper._mcp_payment_required = func._mcp_payment_required
        wrapper._mcp_payment_cents = func._mcp_payment_cents
        wrapper._mcp_payment_currency = func._mcp_payment_currency
        wrapper._mcp_payment_description = func._mcp_payment_description
        wrapper._mcp_payment_basis = func._mcp_payment_basis
        wrapper._mcp_payment_tags = func._mcp_payment_tags

        return wrapper

    return decorator


def _validate_decorator_args(
    estimated_duration: Any,
    annotations: Any,
) -> None:
    """Enforce types on Enum/dataclass-valued decorator args at import time.

    Python doesn't enforce parameter type hints at runtime, so a raw
    string like ``estimated_duration="medium"`` or a foreign enum like
    ``estimated_duration=SomeOtherEnum.X`` slips past the signature and
    later corrupts ``ToolAnnotations.to_dict()`` (which calls
    ``.value`` on the field). The bug that motivated this check —
    ``DurationEstimate.MEDIUM`` (no such member) — already fails at
    decorator-arg evaluation via ``AttributeError``; this guard
    extends the same fail-fast contract to the wrong-type case.

    Args use ``Any`` annotation deliberately: the caller (``mcp_tool``)
    already declares the intended types in its signature, and the
    point of this helper is to enforce them when the runtime can't.

    Raises:
        TypeError: with a message naming the offending argument, the
            received value, and the valid set (for enums).
    """
    if estimated_duration is not None and not isinstance(
        estimated_duration, DurationEstimate
    ):
        valid = ", ".join(m.name for m in DurationEstimate)
        raise TypeError(
            f"@mcp_tool(estimated_duration=...) must be a "
            f"DurationEstimate enum member or None; got "
            f"{type(estimated_duration).__name__}={estimated_duration!r}. "
            f"Valid members: {valid}."
        )

    if annotations is not None and not isinstance(annotations, ToolAnnotations):
        raise TypeError(
            f"@mcp_tool(annotations=...) must be a ToolAnnotations "
            f"instance or None; got {type(annotations).__name__}="
            f"{annotations!r}."
        )


def _build_annotations(
    annotations: Optional[ToolAnnotations],
    progress: bool,
    confirmation_required: bool,
    estimated_duration: Optional[DurationEstimate],
    read_only: bool,
    destructive: bool,
    idempotent: bool,
    cacheable: bool,
) -> Optional[ToolAnnotations]:
    """
    Build ToolAnnotations from explicit object or convenience shortcuts.

    If annotations is provided, shortcuts override its values.
    If only shortcuts are provided, creates new ToolAnnotations.
    Returns None if no annotations specified.
    """
    # Check if any annotation value is non-default
    has_shortcuts = (
        progress or
        confirmation_required or
        estimated_duration is not None or
        read_only or
        destructive or
        idempotent or
        cacheable
    )

    if annotations is None and not has_shortcuts:
        return None

    # Start with provided annotations or defaults
    if annotations is not None:
        result = ToolAnnotations(
            progress=annotations.progress,
            confirmationRequired=annotations.confirmationRequired,
            estimatedDuration=annotations.estimatedDuration,
            readOnly=annotations.readOnly,
            destructive=annotations.destructive,
            idempotent=annotations.idempotent,
            cacheable=annotations.cacheable,
            cacheMaxAge=annotations.cacheMaxAge,
            category=annotations.category,
            tags=list(annotations.tags),
            rateLimit=annotations.rateLimit,
            concurrencyLimit=annotations.concurrencyLimit,
        )
    else:
        result = ToolAnnotations()

    # Override with shortcuts if provided
    if progress:
        result.progress = True
    if confirmation_required:
        result.confirmationRequired = True
    if estimated_duration is not None:
        result.estimatedDuration = estimated_duration
    if read_only:
        result.readOnly = True
    if destructive:
        result.destructive = True
    if idempotent:
        result.idempotent = True
    if cacheable:
        result.cacheable = True

    return result


def _generate_input_schema(
    func: Callable,
    one_of_groups: Optional[List[List[str]]] = None,
) -> Dict[str, Any]:
    """
    Generate JSON Schema for tool input from function signature.

    Inspects type hints and default values to build a complete schema.

    SECURITY: Context parameters (agent_id, ecosystem_id, etc.) are EXCLUDED
    from the schema. LLMs should never see these as fillable fields.
    Context is injected from trusted sources (headers, JWT, session).

    Args:
        func: The function to generate schema for
        one_of_groups: List of parameter groups where exactly one must be provided.
            E.g., [["image_url", "image_base64"]] means exactly one of these must be set.
    """
    from modules.mcp.constants import CONTEXT_PARAMETERS

    sig = inspect.signature(func)
    properties = {}
    required = []

    # Try to get type hints
    try:
        hints = get_type_hints(func)
    except Exception:
        hints = {}

    for param_name, param in sig.parameters.items():
        # Skip self, context object params, and **kwargs
        if param_name in ("self", "kwargs"):
            continue

        # SECURITY: Skip context parameters - these come from trusted sources
        # and should never be exposed in LLM-facing schemas
        if param_name in CONTEXT_PARAMETERS:
            continue

        if param.kind == inspect.Parameter.VAR_KEYWORD:
            continue

        # Get type from hints or annotation
        param_type = hints.get(param_name, param.annotation)

        # Build property schema
        prop_schema = _type_to_json_schema(param_type)

        # Add to properties
        properties[param_name] = prop_schema

        # Check if required (no default value)
        if param.default is inspect.Parameter.empty:
            required.append(param_name)
        elif param.default is not None:
            # Add default to schema
            prop_schema["default"] = param.default

    schema = {
        "type": "object",
        "properties": properties,
        "required": required,
    }

    # Add oneOf constraints if specified
    # This tells LLMs exactly one parameter from each group must be provided
    if one_of_groups:
        one_of_schemas = []
        for group in one_of_groups:
            # Create a schema variant for each parameter in the group
            for param in group:
                if param in properties:
                    # This variant requires this param and forbids others in the group
                    variant = {"required": [param]}
                    # Use "not" to forbid other params in the group
                    # Actually, simpler: just mark which one is required
                    one_of_schemas.append(variant)

        if one_of_schemas:
            schema["oneOf"] = one_of_schemas

    return schema


def _type_to_json_schema(python_type: Any) -> Dict[str, Any]:
    """Convert a Python type annotation to a JSON Schema fragment.

    Container types map to their structural JSON Schema equivalents so external
    agents see callable, well-typed parameters:

      - dict / Dict[...] / Mapping[...]   -> {"type": "object",
                                              "additionalProperties": True}
      - list / List[...] / Sequence[...] / -> {"type": "array"} (+ "items" when
        tuple / set / frozenset              the element type is known)
      - Optional[X] / X | None             -> schema of X
      - Union[A, B]                        -> {"anyOf": [schema(A), schema(B)]}

    Contract: a parameter is NEVER dropped here. Every annotation yields a
    fragment — an unknown/un-annotated type falls back to ``{"type": "string"}``
    (the safest permissive default for an LLM-facing field) rather than being
    skipped. Each call returns a FRESH dict because the caller mutates it (to
    attach ``default``); never return a shared object.
    """
    import types as _types
    from collections.abc import (
        Mapping as _Mapping,
        Sequence as _Sequence,
        Set as _AbcSet,
    )

    def _object_schema() -> Dict[str, Any]:
        # Open-ended object: external agents may supply arbitrary keys.
        return {"type": "object", "additionalProperties": True}

    if python_type is inspect.Parameter.empty:
        return {"type": "string"}

    # Handle string (forward-ref / stringized) annotations. Strip any module
    # qualifier and subscript, e.g. "typing.Dict[str, Any]" -> "Dict".
    if isinstance(python_type, str):
        bare = python_type.strip().strip("'\"").split("[", 1)[0].rsplit(".", 1)[-1]
        string_map = {
            "str": {"type": "string"},
            "int": {"type": "integer"},
            "float": {"type": "number"},
            "bool": {"type": "boolean"},
            "list": {"type": "array"},
            "List": {"type": "array"},
            "tuple": {"type": "array"},
            "Tuple": {"type": "array"},
            "Sequence": {"type": "array"},
            "set": {"type": "array"},
            "frozenset": {"type": "array"},
            "dict": _object_schema(),
            "Dict": _object_schema(),
            "Mapping": _object_schema(),
        }
        return dict(string_map.get(bare, {"type": "string"}))

    # Inspect parameterized generics by ORIGIN first, *before* the bare-name
    # lookup below. This matters because a subscripted alias like List[str] has
    # __name__ == "list" — handling it by name would short-circuit to a bare
    # {"type": "array"} and drop the element type. Origin-first lets List[str]
    # become {"type": "array", "items": {"type": "string"}}.
    origin = getattr(python_type, "__origin__", None)

    # Optional[X] / Union[...] (typing.Union and PEP 604 ``X | Y``).
    union_type = getattr(_types, "UnionType", ())  # () => isinstance is always False on <3.10
    if origin is Union or isinstance(python_type, union_type):
        args = getattr(python_type, "__args__", ())
        non_none_args = [a for a in args if a is not type(None)]
        if len(non_none_args) == 1:
            # Optional[X] - just use X's schema
            return _type_to_json_schema(non_none_args[0])
        if non_none_args:
            # Heterogeneous union: emit anyOf so no arm is silently dropped.
            return {"anyOf": [_type_to_json_schema(a) for a in non_none_args]}
        return {"type": "string"}

    # Mapping-like (Dict[...], Mapping[...], MutableMapping[...]) -> object
    if origin is dict or (isinstance(origin, type) and issubclass(origin, _Mapping)):
        return _object_schema()

    # Sequence/Set-like -> array (but never str/bytes, which are Sequences too).
    if (
        origin in (list, tuple, set, frozenset)
        or (
            isinstance(origin, type)
            and issubclass(origin, (_Sequence, _AbcSet))
            and not issubclass(origin, (str, bytes, bytearray))
        )
    ):
        args = [a for a in getattr(python_type, "__args__", ()) if a is not Ellipsis]
        # Only claim an item type for homogeneous containers (e.g. List[str],
        # Tuple[int, ...]); skip it for heterogeneous Tuple[int, str].
        if len(args) == 1:
            return {"type": "array", "items": _type_to_json_schema(args[0])}
        return {"type": "array"}

    # Bare / concrete types by simple name (str, int, list, dict, NoneType, …).
    # Reached only when there is no parameterized origin handled above.
    type_name = getattr(python_type, "__name__", str(python_type))
    type_map = {
        "str": {"type": "string"},
        "int": {"type": "integer"},
        "float": {"type": "number"},
        "bool": {"type": "boolean"},
        "list": {"type": "array"},
        "List": {"type": "array"},
        "tuple": {"type": "array"},
        "set": {"type": "array"},
        "frozenset": {"type": "array"},
        "dict": _object_schema(),
        "Dict": _object_schema(),
        "NoneType": {"type": "null"},
    }
    if type_name in type_map:
        return dict(type_map[type_name])

    # Default to string for unknown types — never drop the param.
    return {"type": "string"}


def mcp_resource(
    uri: Optional[str] = None,
    uri_template: Optional[str] = None,
    *,
    name: Optional[str] = None,
    title: Optional[str] = None,
    description: Optional[str] = None,
    mime_type: str = "application/json",
    icons: Optional[List[str]] = None,
    annotations: Optional[Dict[str, Any]] = None,
    meta: Optional[Dict[str, Any]] = None,
    # Access control (mirrors @mcp_tool for consistency)
    required_scopes: Optional[List[str]] = None,
    any_scope: Optional[List[str]] = None,
    public: bool = False,
):
    """
    Decorator to register a method as an MCP resource handler.

    MCP resources are URI-addressable, client-controlled context. The client
    decides when to fetch a resource and inject it into the model's context,
    in contrast to tools which the model decides to invoke.

    Provide exactly one of:
        uri: Fixed URI for a concrete resource (e.g. "lf://ontology/capabilities")
        uri_template: RFC 6570 template for parameterized resources
            (e.g. "lf://registry/servers/{server_id}")

    The decorated method:
        - For `uri`: called with no template args; receives only context kwargs
          (ecosystem_id, agent_id, etc.) and must return the resource content.
        - For `uri_template`: called with template params as kwargs plus context.
        - Must return one of:
            * str (text content, uses declared mime_type)
            * bytes (binary content, base64-encoded by framework)
            * dict/list (JSON-serialized, mime_type forced to application/json)

    Example:
        @mcp_resource(
            uri="lf://registry/servers",
            name="mcp-server-registry",
            title="MCP Server Registry",
            description="Catalog of all MCP servers available in this ecosystem",
            mime_type="application/json",
        )
        async def _list_registry_servers(self, ecosystem_id: int | None = None):
            return {"servers": [...]}

        @mcp_resource(
            uri_template="lf://entity/{resource_type}/{resource_id}",
            name="entity",
            description="Dereference a LaborForge entity URI",
        )
        async def _read_entity(
            self,
            resource_type: str,
            resource_id: str,
            ecosystem_id: int | None = None,
        ):
            return EntityService(db).get(resource_type, resource_id).to_dict()
    """
    if (uri is None) == (uri_template is None):
        raise ValueError(
            "mcp_resource requires exactly one of `uri` or `uri_template`"
        )

    def decorator(func: Callable) -> Callable:
        resource_name = name
        if resource_name is None:
            resource_name = func.__name__
            if resource_name.startswith("_"):
                resource_name = resource_name[1:]

        resource_description = description
        if resource_description is None:
            resource_description = func.__doc__ or f"Read {resource_name}"
            if resource_description:
                lines = resource_description.strip().split("\n\n")
                resource_description = lines[0].strip()

        func._mcp_resource = True
        func._mcp_resource_uri = uri
        func._mcp_resource_uri_template = uri_template
        func._mcp_resource_name = resource_name
        func._mcp_resource_title = title
        func._mcp_resource_description = resource_description
        func._mcp_resource_mime_type = mime_type
        func._mcp_resource_icons = icons
        func._mcp_resource_annotations = annotations
        func._mcp_resource_meta = meta
        func._mcp_resource_required_scopes = required_scopes or []
        func._mcp_resource_any_scope = any_scope or []
        func._mcp_resource_public = public

        @wraps(func)
        async def wrapper(*args, **kwargs):
            return await func(*args, **kwargs)

        # Propagate metadata to wrapper for discovery-time introspection
        wrapper._mcp_resource = True
        wrapper._mcp_resource_uri = uri
        wrapper._mcp_resource_uri_template = uri_template
        wrapper._mcp_resource_name = resource_name
        wrapper._mcp_resource_title = title
        wrapper._mcp_resource_description = resource_description
        wrapper._mcp_resource_mime_type = mime_type
        wrapper._mcp_resource_icons = icons
        wrapper._mcp_resource_annotations = annotations
        wrapper._mcp_resource_meta = meta
        wrapper._mcp_resource_required_scopes = required_scopes or []
        wrapper._mcp_resource_any_scope = any_scope or []
        wrapper._mcp_resource_public = public

        return wrapper

    return decorator


def validate_tool_access(
    tool_func: Callable,
    ctx: Any,
) -> tuple[bool, Optional[str]]:
    """
    Validate that a context has required access to execute a tool.

    Checks the tool's access control requirements against the context's scopes.

    Args:
        tool_func: The tool function (with _mcp_* attributes)
        ctx: MCPContext object with scope information

    Returns:
        Tuple of (is_allowed, denial_reason)

    Access Control Logic:
    1. If tool is marked public=True, always allow
    2. If context is internal (our agents), always allow
    3. Check required_scopes (all must be present)
    4. Check any_scope (at least one must be present)
    5. If no scope requirements, require authentication
    """
    # Get access control metadata from tool
    is_public = getattr(tool_func, "_mcp_public", False)
    required_scopes = getattr(tool_func, "_mcp_required_scopes", [])
    any_scope = getattr(tool_func, "_mcp_any_scope", [])
    tool_name = getattr(tool_func, "_mcp_name", tool_func.__name__)

    # 1. Public tools are always accessible
    if is_public:
        return True, None

    # 2. Internal clients (our platform's agents) have full access
    if hasattr(ctx, "is_internal") and ctx.is_internal:
        return True, None

    # 3. Require authentication for non-public tools
    if hasattr(ctx, "is_authenticated") and not ctx.is_authenticated:
        return False, f"Authentication required for tool '{tool_name}'"

    # 4. Check required_scopes (AND logic - all must be present)
    if required_scopes:
        if not hasattr(ctx, "has_all_scopes"):
            return False, f"Context missing scope validation capability"
        if not ctx.has_all_scopes(required_scopes):
            missing = set(required_scopes) - set(getattr(ctx, "scopes", []))
            return False, f"Missing required scopes for '{tool_name}': {sorted(missing)}"

    # 5. Check any_scope (OR logic - at least one must be present)
    if any_scope:
        if not hasattr(ctx, "has_any_scope"):
            return False, f"Context missing scope validation capability"
        if not ctx.has_any_scope(any_scope):
            return False, f"Requires one of scopes for '{tool_name}': {sorted(any_scope)}"

    # 6. If no specific scope requirements but authenticated, allow
    return True, None


def get_tool_scope_requirements(tool_func: Callable) -> Dict[str, Any]:
    """
    Get the scope requirements for a tool function.

    Useful for generating Protected Resource Metadata or tool discovery.

    Args:
        tool_func: The tool function (with _mcp_* attributes)

    Returns:
        Dict with public, required_scopes, any_scope fields
    """
    return {
        "public": getattr(tool_func, "_mcp_public", False),
        "required_scopes": getattr(tool_func, "_mcp_required_scopes", []),
        "any_scope": getattr(tool_func, "_mcp_any_scope", []),
    }
