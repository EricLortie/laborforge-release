"""
MCP Framework Context Extraction

Utilities for extracting execution context from HTTP requests.
Handles both header-based and argument-based context extraction.

Access Control Patterns:
1. Internal: Our platform's agents - validated via X-Agent-ID + X-Ecosystem-ID headers
2. External Authenticated: Third-party agents with OAuth Bearer token or API key
3. Public: Anonymous access (no auth headers)

References:
- MCP Authorization Spec (Nov 2025): https://modelcontextprotocol.io/specification/draft/basic/authorization
- OAuth 2.1: https://datatracker.ietf.org/doc/html/draft-ietf-oauth-v2-1-07
"""

import logging
from typing import Dict, Any, Optional, FrozenSet

from fastapi import Request

from modules.mcp_servers._framework.models import MCPContext
from modules.mcp.constants import MCPScopes, RateLimitTier

logger = logging.getLogger(__name__)


def extract_context(
    request: Request,
    arguments: Optional[Dict[str, Any]] = None,
    secure_context: bool = False,
) -> MCPContext:
    """
    Extract execution context from request headers and/or arguments.

    Args:
        request: FastAPI Request object
        arguments: Tool call arguments (may contain context values)
        secure_context: If True, ONLY use headers (prevents privilege escalation)

    Returns:
        MCPContext with extracted values including access control info

    Security Notes:
        - When secure_context=True, arguments are NOT used for ecosystem_id/agent_id
        - This prevents users from injecting context to access other ecosystems
        - Use secure_context=True for admin/security-sensitive servers

    Access Control:
        - Internal clients: Have X-Agent-ID header (our platform's agents)
        - External OAuth: Have Authorization: Bearer <token> header
        - External API Key: Have X-API-Key header
        - Public: No auth headers (anonymous access)
    """
    arguments = arguments or {}

    # Always extract from headers first (authoritative source)
    ecosystem_id = _extract_int_header(request, "X-Ecosystem-ID")
    agent_id = _extract_int_header(request, "X-Agent-ID")
    user_id = _extract_int_header(request, "X-User-ID")
    conversation_id = _extract_int_header(request, "X-Conversation-ID")
    request_id = request.headers.get("X-Request-ID")

    # If not in secure mode, fall back to arguments
    if not secure_context:
        if ecosystem_id is None:
            ecosystem_id = _extract_int_arg(arguments, "ecosystem_id")
        if agent_id is None:
            agent_id = _extract_int_arg(arguments, "agent_id")
        if user_id is None:
            user_id = _extract_int_arg(arguments, "user_id")
        if conversation_id is None:
            conversation_id = _extract_int_arg(arguments, "conversation_id")

    # Build raw headers dict for debugging
    raw_headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower().startswith("x-")
    }

    # Determine access control info
    auth_info = _extract_auth_info(request)

    return MCPContext(
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        user_id=user_id,
        conversation_id=conversation_id,
        request_id=request_id,
        raw_headers=raw_headers,
        # Access control fields
        client_type=auth_info["client_type"],
        scopes=auth_info["scopes"],
        api_key_id=auth_info["api_key_id"],
        external_agent_id=auth_info["external_agent_id"],
        rate_limit_tier=auth_info["rate_limit_tier"],
        is_authenticated=auth_info["is_authenticated"],
        jwt_subject=auth_info.get("jwt_subject"),
        jwt_issuer=auth_info.get("jwt_issuer"),
        jwt_expires_at=auth_info.get("jwt_expires_at"),
    )


def _extract_auth_info(request: Request) -> Dict[str, Any]:
    """
    Extract authentication and authorization info from request.

    Determines client type and scopes based on:
    1. Internal: Has X-Agent-ID header (our platform's agents)
    2. External OAuth: Has valid Authorization: Bearer token
    3. External API Key: Has valid X-API-Key header
    4. Public: No valid auth (anonymous access)

    Returns:
        Dict with client_type, scopes, api_key_id, external_agent_id,
        rate_limit_tier, is_authenticated, and JWT claims
    """
    # Default: unauthenticated public access
    result = {
        "client_type": "public",
        "scopes": frozenset(MCPScopes.guest_scopes()),
        "api_key_id": None,
        "external_agent_id": None,
        "rate_limit_tier": RateLimitTier.GUEST,
        "is_authenticated": False,
        "jwt_subject": None,
        "jwt_issuer": None,
        "jwt_expires_at": None,
    }

    # Check for internal client (our platform's agents)
    # Internal clients have X-Agent-ID set by our gateway/proxy
    agent_id = _extract_int_header(request, "X-Agent-ID")
    if agent_id is not None:
        result["client_type"] = "internal"
        result["scopes"] = frozenset(MCPScopes.internal_scopes())
        result["rate_limit_tier"] = RateLimitTier.INTERNAL
        result["is_authenticated"] = True
        return result

    # Check for OAuth Bearer token
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]
        jwt_info = _validate_oauth_token(token)
        if jwt_info.get("valid"):
            result["client_type"] = "external"
            result["scopes"] = frozenset(jwt_info.get("scopes", []))
            result["external_agent_id"] = jwt_info.get("external_agent_id")
            result["rate_limit_tier"] = RateLimitTier.REGISTERED
            result["is_authenticated"] = True
            result["jwt_subject"] = jwt_info.get("sub")
            result["jwt_issuer"] = jwt_info.get("iss")
            result["jwt_expires_at"] = jwt_info.get("exp")
            return result

    # Check for API key
    api_key = request.headers.get("X-API-Key")
    if api_key:
        key_info = _validate_api_key(api_key)
        if key_info.get("valid"):
            result["client_type"] = "external"
            result["scopes"] = frozenset(key_info.get("scopes", []))
            result["api_key_id"] = key_info.get("api_key_id")
            result["external_agent_id"] = key_info.get("external_agent_id")
            result["rate_limit_tier"] = RateLimitTier.REGISTERED
            result["is_authenticated"] = True
            return result

    # No valid auth - public access
    return result


def _validate_oauth_token(token: str) -> Dict[str, Any]:
    """
    Validate OAuth 2.1 Bearer token and extract claims.

    Args:
        token: JWT Bearer token

    Returns:
        Dict with valid=True/False and extracted claims if valid
    """
    try:
        from modules.mcp.oauth import validate_bearer_token
        return validate_bearer_token(token)
    except ImportError:
        logger.debug("OAuth validation module not available")
        return {"valid": False}
    except Exception as e:
        logger.warning(f"OAuth token validation failed: {e}")
        return {"valid": False}


def _validate_api_key(api_key: str) -> Dict[str, Any]:
    """
    Validate API key and return associated permissions.

    Args:
        api_key: API key string

    Returns:
        Dict with valid=True/False and associated info if valid
    """
    try:
        from modules.mcp.api_keys import validate_api_key
        return validate_api_key(api_key)
    except ImportError:
        logger.debug("API key validation module not available")
        return {"valid": False}
    except Exception as e:
        logger.warning(f"API key validation failed: {e}")
        return {"valid": False}


def _extract_int_header(request: Request, header_name: str) -> Optional[int]:
    """Safely extract integer value from header."""
    value = request.headers.get(header_name)
    if value is not None:
        try:
            return int(value)
        except (ValueError, TypeError):
            logger.warning(f"Invalid integer in header {header_name}: {value}")
    return None


def _extract_int_arg(arguments: Dict[str, Any], key: str) -> Optional[int]:
    """Safely extract integer value from arguments dict."""
    value = arguments.get(key)
    if value is not None:
        try:
            return int(value)
        except (ValueError, TypeError):
            logger.warning(f"Invalid integer in argument {key}: {value}")
    return None


def resolve_ecosystem_id(
    ecosystem_id_or_slug: Any,
    db=None,
) -> Optional[int]:
    """
    Resolve ecosystem identifier to an integer ID.

    Accepts:
    - Integer ID (returned as-is)
    - String slug (e.g., "the-lofts")
    - String name (e.g., "The Lofts")
    - None (returns None)

    Args:
        ecosystem_id_or_slug: Integer ID, slug string, name string, or None
        db: Optional database session (will create if not provided)

    Returns:
        Integer ecosystem ID or None if not found/invalid

    Usage in MCP tools:
        ecosystem_id = resolve_ecosystem_id(ecosystem_id)
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
    """
    if ecosystem_id_or_slug is None:
        return None

    # Already an integer
    if isinstance(ecosystem_id_or_slug, int):
        return ecosystem_id_or_slug

    # Try to convert string to int first
    if isinstance(ecosystem_id_or_slug, str):
        try:
            return int(ecosystem_id_or_slug)
        except ValueError:
            pass

        # Look up by slug or name
        from modules.database import SessionLocal
        from modules.models import Ecosystem

        close_db = False
        if db is None:
            db = SessionLocal()
            close_db = True

        try:
            # Try slug match first (case-insensitive)
            ecosystem = db.query(Ecosystem).filter(
                Ecosystem.slug.ilike(ecosystem_id_or_slug)
            ).first()

            if not ecosystem:
                # Try name match (case-insensitive)
                ecosystem = db.query(Ecosystem).filter(
                    Ecosystem.name.ilike(ecosystem_id_or_slug)
                ).first()

            if ecosystem:
                return ecosystem.id

            logger.warning(f"Could not resolve ecosystem: {ecosystem_id_or_slug}")
            return None
        finally:
            if close_db:
                db.close()

    # Unknown type
    logger.warning(f"Invalid ecosystem_id type: {type(ecosystem_id_or_slug)}")
    return None


def merge_context_to_kwargs(
    ctx: MCPContext,
    kwargs: Dict[str, Any],
    include_context_object: bool = False,
) -> Dict[str, Any]:
    """
    Merge context values into kwargs for tool handler.

    Args:
        ctx: MCPContext object
        kwargs: Existing kwargs dict
        include_context_object: If True, add 'ctx' key with full MCPContext

    Returns:
        New kwargs dict with context values merged
    """
    result = dict(kwargs)

    # Add individual context values
    result["ecosystem_id"] = ctx.ecosystem_id
    result["agent_id"] = ctx.agent_id
    result["user_id"] = ctx.user_id
    result["conversation_id"] = ctx.conversation_id

    # Optionally include full context object
    if include_context_object:
        result["ctx"] = ctx

    return result
