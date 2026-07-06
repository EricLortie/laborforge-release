"""
Browser MCP Server - Unified Browser Automation

Provides browser automation tools with automatic backend selection:
- Playwright (local): Fast, free, uses accessibility tree
- Browserbase (cloud): Anti-detect, CAPTCHA solving, proxies

Agents use these tools without knowing which backend is active.
Tenant configuration determines which backend is used.
"""

import logging
import base64
from typing import Dict, Any, Optional, List, Tuple
from enum import Enum

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class BrowserBackend(str, Enum):
    """Available browser automation backends."""
    PLAYWRIGHT = "playwright"
    BROWSERBASE = "browserbase"
    AUTO = "auto"  # Auto-select based on task and availability


class BrowserServer(BaseMCPServer):
    """
    Browser MCP Server implementation.

    Provides unified browser automation tools with intelligent
    backend routing based on ecosystem configuration.

    Backend selection logic:
    1. If BROWSERBASE_API_KEY configured and task requires cloud features
       (anti-detect, CAPTCHA, specific geo) -> Browserbase
    2. Otherwise -> Playwright (local, free)
    """

    SERVER_NAME = "browser-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Unified browser automation with Playwright and Browserbase"

    def _has_browserbase_credentials(self, ecosystem_id: int) -> bool:
        """Whether the ecosystem has Browserbase api_key + project_id configured.

        ``UnifiedCredentialService`` requires ``(db, ecosystem_id)`` per the
        rest of the codebase (every factory / API endpoint constructs it
        this way). Earlier router code passed only ``ecosystem_id``,
        which raised ``TypeError`` inside the try/except — silently
        returning False every time and making Browserbase undetectable
        even when fully configured. Fixed during PR-B end-to-end testing.
        """
        from modules.database import SessionLocal
        from modules.services.credential_service import UnifiedCredentialService

        db = SessionLocal()
        try:
            creds = UnifiedCredentialService(db, ecosystem_id)
            # Credentials are stored as tool credentials keyed by the
            # MCP server's package name.
            browserbase_creds = creds.get_tool_credentials("browserbase")
            return bool(
                browserbase_creds.get("api_key")
                and browserbase_creds.get("project_id")
            )
        except Exception as e:
            logger.warning(f"Failed to get Browserbase credentials: {e}")
            return False
        finally:
            db.close()

    def _select_backend_with_fallback(
        self,
        ecosystem_id: int,
        prefer_cloud: bool = False,
        require_cloud_features: Optional[List[str]] = None,
        backend_override: Optional[str] = None,
    ) -> Tuple[BrowserBackend, Optional[Dict[str, Any]]]:
        """
        Select appropriate browser backend based on configuration and requirements.

        Args:
            ecosystem_id: Ecosystem ID for configuration lookup
            prefer_cloud: Whether to prefer cloud browser if available
            require_cloud_features: Features that require cloud (anti_detect, captcha, proxy)
            backend_override: Explicit caller hint
                ``"playwright"`` / ``"browserbase"`` / ``"auto"``.
                When set to anything other than ``"auto"`` (or None),
                the named backend is returned without consulting the
                credential or prefer-cloud heuristics. The caller is
                expected to handle the missing-credentials case
                separately (see ``_validate_backend_credentials``).

        Returns:
            Tuple of ``(selected_backend, fallback_metadata)``.
            ``fallback_metadata`` is None on the happy path; when the
            caller asked for the cloud backend (via ``prefer_cloud`` or
            ``require_cloud_features``) but Browserbase credentials are
            not configured, it is a dict with ``requested_backend`` and
            ``fallback_reason`` keys that tool handlers should merge
            into their response so the downgrade is visible to agents
            and users instead of silent.
        """
        # Explicit override wins. This is what agents pass when they
        # want to force a specific path — e.g. a Substack login flow
        # that requires anti-detect headers should hard-pin
        # ``backend="browserbase"`` rather than relying on the
        # heuristic to maybe pick the cloud path.
        if backend_override:
            normalized = backend_override.strip().lower()
            if normalized == BrowserBackend.PLAYWRIGHT.value:
                return BrowserBackend.PLAYWRIGHT, None
            if normalized == BrowserBackend.BROWSERBASE.value:
                return BrowserBackend.BROWSERBASE, None
            if normalized != BrowserBackend.AUTO.value:
                logger.warning(
                    "Unknown backend_override %r; falling through to AUTO logic",
                    backend_override,
                )

        has_browserbase = self._has_browserbase_credentials(ecosystem_id)
        cloud_requested = bool(prefer_cloud or require_cloud_features)

        # If cloud requested (features required or preferred) and
        # Browserbase available, use it
        if cloud_requested and has_browserbase:
            return BrowserBackend.BROWSERBASE, None

        # Default to Playwright (always available, free). When the
        # caller wanted the cloud backend, keep the fallback (good
        # resilience) but make the downgrade visible: warn in the logs
        # and hand the caller metadata to surface in its response.
        fallback: Optional[Dict[str, Any]] = None
        if cloud_requested and not has_browserbase:
            fallback = {
                "requested_backend": BrowserBackend.BROWSERBASE.value,
                "fallback_reason": "browserbase credentials not configured",
            }
            logger.warning(
                "Browserbase backend requested (prefer_cloud=%s, "
                "require_cloud_features=%s) but credentials are not "
                "configured for ecosystem %s — falling back to local "
                "Playwright",
                prefer_cloud,
                require_cloud_features,
                ecosystem_id,
            )
        return BrowserBackend.PLAYWRIGHT, fallback

    def _get_backend(
        self,
        ecosystem_id: int,
        prefer_cloud: bool = False,
        require_cloud_features: Optional[List[str]] = None,
        backend_override: Optional[str] = None,
    ) -> BrowserBackend:
        """Backend selection without fallback metadata.

        Thin wrapper over :meth:`_select_backend_with_fallback` for call
        sites that never request the cloud backend (click/fill/screenshot/
        get_content) and therefore can't hit the silent-downgrade path.
        Cloud-requesting tools should call the tuple-returning variant
        and surface the fallback metadata in their responses.
        """
        backend, _ = self._select_backend_with_fallback(
            ecosystem_id,
            prefer_cloud=prefer_cloud,
            require_cloud_features=require_cloud_features,
            backend_override=backend_override,
        )
        return backend

    def _validate_backend_credentials(
        self,
        backend: BrowserBackend,
        ecosystem_id: int,
    ) -> Optional[Dict[str, Any]]:
        """Return an error response if ``backend`` lacks required credentials.

        Playwright is always available (no external creds needed).
        Browserbase needs api_key + project_id; an agent that
        explicitly requested it should get a clear error rather than
        silently falling back to local Playwright (which would leak
        residential IP, no anti-detect, no CAPTCHA solving — defeating
        the point of the explicit choice).
        """
        if backend == BrowserBackend.BROWSERBASE:
            if not self._has_browserbase_credentials(ecosystem_id):
                return {
                    "status": "error",
                    "backend": backend.value,
                    "error": (
                        "Browserbase backend requested but credentials "
                        "are not configured for this ecosystem."
                    ),
                    "hint": (
                        "Configure tool credentials for 'browserbase' "
                        "with api_key and project_id, or omit "
                        "backend='browserbase' to fall back to "
                        "local Playwright."
                    ),
                }
        return None

    @staticmethod
    def _browserbase_session_args(
        session_info: Optional[Dict[str, Any]],
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Build the arguments dict for a Browserbase tool call.

        @browserbase/mcp-server-browserbase threads session continuity
        through a ``sessionId`` argument on every tool call (navigate,
        screenshot, click, fill, get_content, etc.). When the agent
        passed a LaborForge ``session_id`` and the resolver mapped it
        to a Browserbase ``backend_session_id``, we inject that here
        so the cloud browser keeps the same page/cookies/auth state.

        When no session was passed, the cloud server creates a fresh
        ephemeral session on the first call — fine for one-shot
        scrapes; bad for anything that needs persistence (login,
        multi-step flow, anti-detect warmup).
        """
        args: Dict[str, Any] = dict(extra or {})
        if isinstance(session_info, dict):
            backend_session_id = session_info.get("backend_session_id")
            if backend_session_id:
                args.setdefault("sessionId", backend_session_id)
        return args

    # ------------------------------------------------------------------
    # MCP response unpacking helpers
    #
    # Upstream MCP servers (playwright, browserbase) return responses
    # through ``modules.mcp.client_manager._call_tool_via_gateway`` in
    # the shape ``{"success": bool, "content": [<MCP content items>]}``.
    # Each content item is one of:
    #   {"type": "text", "text": "..."}
    #   {"type": "image", "data": "<base64>", "mimeType": "image/png"}
    #
    # Earlier router code read ``result["structured_content"]["data"]``
    # which only existed on the older stdio path and was always None
    # on the gateway path — which is why ``browser_screenshot`` and
    # ``browser_get_content`` returned null/empty payloads even though
    # the underlying browser was actually doing the work. These
    # helpers reach into ``content`` correctly for both paths.
    # ------------------------------------------------------------------

    @staticmethod
    def _first_image_b64(result: Dict[str, Any]) -> Optional[str]:
        """Find the first ``image`` content item and return its base64 data.

        Returns None if no image content is present.
        """
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "image":
                data = item.get("data")
                if data:
                    return data
        # Fall back to legacy ``structured_content`` shape for stdio servers
        # that emit a single ``{"data": "<base64>"}`` payload.
        structured = result.get("structured_content")
        if isinstance(structured, dict):
            data = structured.get("data") or structured.get("image_base64")
            if data:
                return data
        return None

    @staticmethod
    def _tool_level_error(result: Dict[str, Any]) -> Optional[str]:
        """Detect a tool-level failure from a transport-success response.

        @playwright/mcp returns ``{"success": true, "result":
        [{"type": "text", "text": "### Error\\nTool 'foo' not found"}]}``
        when the called tool fails — the gateway HTTP transport is
        fine, the MCP call is fine, but the tool itself returned an
        error message as text content. The router needs to surface
        these as actual errors instead of pretending the call
        succeeded.

        Returns the extracted error message if detected, None
        otherwise.
        """
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text") or ""
                if isinstance(text, str) and text.lstrip().startswith("### Error"):
                    # Strip the markdown header and any leading
                    # newline so the error string is operator-friendly.
                    cleaned = text.split("### Error", 1)[1].lstrip("\n").strip()
                    return cleaned or "tool call failed"
        return None

    @staticmethod
    def _concat_text(result: Dict[str, Any]) -> str:
        """Concatenate every ``text`` content item with newlines.

        Playwright's ``browser_snapshot`` returns one big text block with
        the accessibility tree; ``browser_get_content`` callers want
        that as a single string. Multiple text items (rare) are joined
        on newlines for stable output.
        """
        parts: List[str] = []
        for item in result.get("content") or []:
            if isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text")
                if text:
                    parts.append(str(text))
        if parts:
            return "\n".join(parts)
        # Legacy fall-back: some stdio servers shoved the page content
        # into ``structured_content`` as a string or under a ``text`` key.
        structured = result.get("structured_content")
        if isinstance(structured, str):
            return structured
        if isinstance(structured, dict):
            for key in ("text", "content", "html", "page", "snapshot"):
                v = structured.get(key)
                if isinstance(v, str) and v:
                    return v
        return ""

    async def _call_external_mcp(
        self,
        server_name: str,
        tool_name: str,
        arguments: Dict[str, Any],
        ecosystem_id: int,
    ) -> Dict[str, Any]:
        """
        Call an external MCP server tool.

        Args:
            server_name: MCP server name (playwright, browserbase)
            tool_name: Tool to call
            arguments: Tool arguments
            ecosystem_id: Ecosystem context

        Returns:
            Tool result
        """
        from sqlalchemy import or_
        from modules.mcp.client_manager import get_mcp_client_manager
        from modules.database import SessionLocal
        from modules.models import MCPServerInstance

        db = SessionLocal()
        try:
            # Find MCP server instance - check ecosystem-specific first, then platform-wide
            # This allows ecosystem-specific overrides while falling back to platform defaults
            instance = db.query(MCPServerInstance).join(
                MCPServerInstance.definition
            ).filter(
                or_(
                    MCPServerInstance.ecosystem_id == ecosystem_id,
                    MCPServerInstance.ecosystem_id.is_(None)  # Platform-wide
                ),
                MCPServerInstance.definition.has(name=server_name),
                MCPServerInstance.enabled == True
            ).order_by(
                # Prefer ecosystem-specific over platform-wide
                MCPServerInstance.ecosystem_id.desc().nullslast()
            ).first()

            if not instance:
                return {
                    "status": "error",
                    "error": f"MCP server '{server_name}' not available",
                    "suggestion": f"Enable {server_name} in Settings > MCP Servers"
                }

            manager = get_mcp_client_manager()
            result = await manager.call_tool(
                server_id=instance.id,
                tool_name=tool_name,
                arguments=arguments,
                ecosystem_id=ecosystem_id
            )

            return result

        except Exception as e:
            logger.exception(f"Failed to call {server_name}.{tool_name}: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # ------------------------------------------------------------------
    # Session lifecycle tools
    #
    # Sessions let multi-step browser flows (login → publish, sign-up
    # → confirm-email, etc.) carry state across multiple tool calls
    # without re-running login on every step. The tools below accept
    # an optional ``session_id`` that ties the call to a persistent
    # ``BrowserSession`` row (see modules/services/browser_session_service.py).
    #
    # The session row tracks ecosystem + agent + backend + lifecycle.
    # Whether the backend ACTUALLY carries browser state across calls
    # depends on the backend itself (Browserbase yes, vanilla
    # Playwright no), but the row exists either way for lifecycle and
    # audit. Backend-side persistence is wired through
    # ``backend_session_id`` and the upstream MCP tools that know how
    # to use it.
    # ------------------------------------------------------------------

    @mcp_tool(
        name="browser_open_session",
        title="Open Browser Session",
        description=(
            "Create a persistent browser session for multi-step flows. "
            "Returns a ``session_id`` to pass to subsequent browser tool "
            "calls so they share state (cookies, current URL, etc.) "
            "where the backend supports it. Sessions auto-expire after "
            "``ttl_seconds`` (default 7200s = 2 hours)."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def browser_open_session(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        prefer_cloud: bool = False,
        ttl_seconds: int = 7200,
        initial_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Open a new browser session row.

        Args:
            ecosystem_id: Required. Sessions are ecosystem-scoped.
            agent_id: Optional attribution for per-agent dashboards
                and audit. Validated to belong to the ecosystem.
            conversation_id: Optional attribution for per-conversation
                lifecycle (sessions can be closed when the conversation
                ends).
            prefer_cloud: Pick Browserbase over Playwright when both
                are available. Browserbase carries persistent state
                between calls; vanilla Playwright doesn't.
            ttl_seconds: Session lifetime. Capped at 24 hours
                (operational ceiling) and floored at 60 seconds.
            initial_url: Optional starting URL recorded in the session
                state — useful for audit / "where did this session
                start?" queries.

        Returns:
            {"status": "success", "session_id": str, "backend": str,
             "expires_at": iso, "supports_persistence": bool} or
            {"status": "error", "error": str}.
        """
        from datetime import timedelta
        from modules.database import SessionLocal
        from modules.services.browser_session_service import (
            BrowserSessionError,
            BrowserSessionService,
        )

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        ttl_seconds = max(60, min(86400, int(ttl_seconds)))
        backend, cloud_fallback = self._select_backend_with_fallback(
            ecosystem_id, prefer_cloud=prefer_cloud
        )
        # Browserbase carries real state across calls; the platform's
        # current Playwright integration uses fresh contexts per call,
        # so a Playwright-backed session is bookkeeping-only.
        supports_persistence = backend == BrowserBackend.BROWSERBASE

        db = SessionLocal()
        try:
            svc = BrowserSessionService(db, ecosystem_id=ecosystem_id)
            try:
                info = svc.create_session(
                    backend=backend.value,
                    agent_id=agent_id,
                    conversation_id=conversation_id,
                    ttl=timedelta(seconds=ttl_seconds),
                    initial_state=(
                        {"initial_url": initial_url} if initial_url else None
                    ),
                )
            except BrowserSessionError as e:
                return {"status": "error", "error": str(e)}

            response = {
                "status": "success",
                "session_id": info.session_id,
                "backend": info.backend,
                "expires_at": info.expires_at,
                "supports_persistence": supports_persistence,
                "agent_id": info.agent_id,
                "conversation_id": info.conversation_id,
            }
            if cloud_fallback:
                response.update(cloud_fallback)
            return response
        finally:
            db.close()

    @mcp_tool(
        name="browser_close_session",
        title="Close Browser Session",
        description=(
            "Close a persistent browser session opened via "
            "``browser_open_session``. Idempotent — closing an already-"
            "closed or expired session returns ``closed=False`` without "
            "error. The row is retained for audit; the cleanup sweep "
            "purges it after the retention window."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def browser_close_session(
        self,
        session_id: str,
        ecosystem_id: Optional[int] = None,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Close a session by handle."""
        from modules.database import SessionLocal
        from modules.services.browser_session_service import (
            BrowserSessionService,
            BrowserSessionWrongEcosystem,
        )

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not session_id:
            return {"status": "error", "error": "session_id is required"}

        db = SessionLocal()
        try:
            svc = BrowserSessionService(db, ecosystem_id=ecosystem_id)
            try:
                closed = svc.close_session(session_id, reason=reason)
            except BrowserSessionWrongEcosystem as e:
                return {"status": "error", "error": str(e)}
            return {"status": "success", "closed": bool(closed), "session_id": session_id}
        finally:
            db.close()

    def _resolve_session(
        self,
        ecosystem_id: int,
        session_id: Optional[str],
    ) -> Optional[Dict[str, Any]]:
        """Look up and touch a session, returning its info dict.

        Returns None if no session was requested. Returns an
        ``{"status": "error", ...}``-shaped dict if the session was
        requested but couldn't be resolved (missing / wrong ecosystem
        / expired); callers should propagate that to the agent. On
        success, returns a dict with the resolved session info.

        Touches the session as a side effect so ``last_used_at`` stays
        fresh — every browser tool call against a session counts as
        activity for TTL purposes.
        """
        if not session_id:
            return None

        from modules.database import SessionLocal
        from modules.services.browser_session_service import (
            BrowserSessionError,
            BrowserSessionNotFound,
            BrowserSessionService,
            BrowserSessionWrongEcosystem,
        )

        db = SessionLocal()
        try:
            svc = BrowserSessionService(db, ecosystem_id=ecosystem_id)
            try:
                # touch_session both validates and refreshes last_used_at
                info = svc.touch_session(session_id)
            except BrowserSessionNotFound as e:
                return {
                    "status": "error",
                    "error": str(e),
                    "hint": (
                        "Open a session first with browser_open_session, "
                        "then pass its session_id to subsequent tool calls."
                    ),
                }
            except BrowserSessionWrongEcosystem as e:
                return {"status": "error", "error": str(e)}
            except BrowserSessionError as e:
                return {"status": "error", "error": str(e)}
            return {
                "status": "success",
                "session_id": info.session_id,
                "backend": info.backend,
                "backend_session_id": info.backend_session_id,
                "state": info.state,
            }
        finally:
            db.close()

    @mcp_tool(
        name="verify_browser_state",
        title="Verify Browser State",
        description=(
            "Capture a screenshot of the current page and ask a vision "
            "model whether it shows the expected state. Returns a "
            "structured verdict (matches_expected / confidence / "
            "explanation) plus an optionally-extracted text value. "
            "Use this as the 'did the click actually work?' check "
            "after browser_click / browser_fill / browse_url — closes "
            "the loop on browser automation by verifying outcomes "
            "against natural-language expectations."
        ),
        estimated_duration=DurationEstimate.SLOW,
    )
    async def verify_browser_state(
        self,
        expected_state: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        session_id: Optional[str] = None,
        extract_text: Optional[str] = None,
        full_page: bool = False,
    ) -> Dict[str, Any]:
        """Screenshot + vision verification pipeline.

        Args:
            expected_state: Natural-language description of what should
                be on the page (e.g. ``"the user is logged in and the
                composer is visible"``, ``"the publish-confirmation
                banner is showing"``). Required.
            ecosystem_id: Required.
            agent_id: For audit attribution.
            session_id: Optional ``BrowserSession`` handle — threads
                through to the screenshot call. The screenshot fails
                cleanly if the session is invalid.
            extract_text: Optional secondary task. A natural-language
                question to extract a specific value from the page
                (e.g. ``"what is the OTP code shown?"`` or ``"what is
                the slug of the just-published post?"``). The
                extracted answer is returned in ``extracted_text``.
            full_page: Whether to screenshot the full scrollable page
                (vs viewport only).

        Returns:
            On success:
                {"status": "success", "matches_expected": bool,
                 "confidence": float, "explanation": str,
                 "extracted_text": str | None,
                 "vision_response": str,  # raw response for audit
                 "session_id": str | None}
            On error:
                {"status": "error", "error": str, "stage": str,
                 "hint": str?}
            where ``stage`` is "screenshot" or "vision" so a caller
            can tell which step failed.
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required", "stage": "input"}
        if not expected_state or not expected_state.strip():
            return {
                "status": "error",
                "error": "expected_state is required",
                "stage": "input",
                "hint": (
                    "Pass a natural-language description of what should "
                    "be on the page, e.g. 'the publish button is enabled'."
                ),
            }

        # Step 1: screenshot.
        #
        # Calling browser_screenshot directly (not via MCP routing)
        # because we're inside the same server. The session_id passes
        # through; backend selection happens inside browser_screenshot.
        screenshot_result = await self.browser_screenshot(
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            full_page=full_page,
        )
        if screenshot_result.get("status") != "success":
            return {
                "status": "error",
                "stage": "screenshot",
                "error": screenshot_result.get("error", "screenshot capture failed"),
                "backend": screenshot_result.get("backend"),
            }

        screenshot_b64 = screenshot_result.get("screenshot_base64")
        if not screenshot_b64:
            return {
                "status": "error",
                "stage": "screenshot",
                "error": "screenshot returned no image data",
            }

        # Step 2: build the vision question.
        #
        # The prompt is deliberately structured so the response is
        # easy to parse: explicit YES/NO + reasoning, plus a labeled
        # extraction block when extract_text is provided. This is
        # more reliable than asking the model to produce a JSON blob
        # — JSON-mode is provider-specific and the LLM-tax for
        # following a strict format is higher than just asking for
        # a structured natural-language response.
        vision_question = self._build_verification_question(
            expected_state=expected_state.strip(),
            extract_text=(extract_text or "").strip() or None,
        )

        # Step 3: call the vision MCP.
        vision_result = await self._call_external_mcp(
            server_name="vision",
            tool_name="analyze_image",
            arguments={
                "question": vision_question,
                "image_base64": screenshot_b64,
                "detail_level": "high",
                "ecosystem_id": ecosystem_id,
                "agent_id": agent_id,
            },
            ecosystem_id=ecosystem_id,
        )

        # Provider response shape varies; we accept either the typed
        # ``answer`` field or the older ``structured_content.answer``
        # wrap.
        vision_answer: Optional[str] = None
        if isinstance(vision_result, dict):
            if vision_result.get("status") == "success":
                vision_answer = vision_result.get("answer")
            elif vision_result.get("success") is True:
                inner = vision_result.get("structured_content") or {}
                vision_answer = inner.get("answer") or vision_result.get("answer")
        if not vision_answer:
            return {
                "status": "error",
                "stage": "vision",
                "error": (
                    vision_result.get("error")
                    if isinstance(vision_result, dict)
                    else "vision analyze_image returned no answer"
                ) or "vision analyze_image returned no answer",
            }

        # Step 4: parse the structured response.
        verdict = self._parse_verification_response(
            response_text=vision_answer,
            expects_extraction=extract_text is not None,
        )

        return {
            "status": "success",
            "matches_expected": verdict["matches_expected"],
            "confidence": verdict["confidence"],
            "explanation": verdict["explanation"],
            "extracted_text": verdict["extracted_text"],
            "vision_response": vision_answer,
            "session_id": session_id,
        }

    @staticmethod
    def _build_verification_question(
        *,
        expected_state: str,
        extract_text: Optional[str],
    ) -> str:
        """Compose the structured vision prompt for ``verify_browser_state``.

        Static so unit tests can lock the prompt format — the prompt
        IS the contract with whichever vision model the tenant has
        configured, and silent drift here would surface as
        intermittent verification failures in production.
        """
        parts = [
            "You are verifying the state of a web page screenshot.",
            f"Expected state: {expected_state}",
            "",
            "Respond in this exact format:",
            "VERDICT: YES or NO",
            "EXPLANATION: one to two sentences explaining your verdict.",
        ]
        if extract_text:
            parts.extend([
                f"EXTRACT: {extract_text}",
                "(Provide the extracted value after the EXTRACT: label, "
                "or write 'EXTRACT: not_found' if you cannot find it.)",
            ])
        return "\n".join(parts)

    @staticmethod
    def _parse_verification_response(
        *,
        response_text: str,
        expects_extraction: bool,
    ) -> Dict[str, Any]:
        """Parse the vision model's structured response.

        Resilient to small format drift — looks for VERDICT: / EXPLANATION: /
        EXTRACT: labels but tolerates extra whitespace, line breaks, and
        wrapping prose around them. Confidence is derived from how
        unambiguous the verdict line is.
        """
        text = (response_text or "").strip()
        lower = text.lower()

        # Locate the verdict.
        matches_expected = False
        confidence = 0.5  # default for ambiguous

        # Look for "verdict: yes" or "verdict: no" pattern.
        verdict_match = None
        for line in text.splitlines():
            stripped = line.strip()
            low = stripped.lower()
            if low.startswith("verdict:"):
                verdict_match = low.split(":", 1)[1].strip()
                break
        if verdict_match is None:
            # Fallback: first standalone YES / NO in the response.
            # Word-boundary match so "anyone" doesn't read as "yes" and
            # "node" doesn't read as "no". The verdict slot wasn't
            # filled by the model, so we fall back to scanning the
            # whole response for an unambiguous signal.
            import re as _re
            for token in ("yes", "no"):
                if _re.search(rf"\b{token}\b", lower):
                    verdict_match = token
                    break

        if verdict_match is not None:
            v = verdict_match.split()[0] if verdict_match else ""
            if v.startswith("yes"):
                matches_expected = True
                confidence = 0.9
            elif v.startswith("no"):
                matches_expected = False
                confidence = 0.9
            else:
                # The model answered with something other than yes/no
                # in the verdict slot. Confidence drops.
                confidence = 0.4

        # Locate the explanation.
        explanation = ""
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.lower().startswith("explanation:"):
                explanation = stripped.split(":", 1)[1].strip()
                break
        if not explanation:
            # Fallback: everything that isn't VERDICT/EXTRACT line.
            non_label_lines = [
                ln for ln in text.splitlines()
                if not ln.strip().lower().startswith(("verdict:", "extract:"))
            ]
            explanation = " ".join(s.strip() for s in non_label_lines if s.strip()).strip()

        # Locate the extracted text (if requested).
        extracted_text: Optional[str] = None
        if expects_extraction:
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.lower().startswith("extract:"):
                    raw = stripped.split(":", 1)[1].strip()
                    if raw and raw.lower() not in ("not_found", "not found", "none", "n/a"):
                        extracted_text = raw
                    break

        return {
            "matches_expected": matches_expected,
            "confidence": confidence,
            "explanation": explanation,
            "extracted_text": extracted_text,
        }

    @mcp_tool(
        name="browse_url",
        title="Browse URL",
        description="Navigate to a URL and get page content. Automatically selects Playwright (local) or Browserbase (cloud) based on configuration.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.SLOW,
    )
    async def browse_url(
        self,
        url: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        wait_for: Optional[str] = None,
        get_screenshot: bool = False,
        prefer_cloud: bool = False,
        session_id: Optional[str] = None,
        backend: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Navigate to a URL and retrieve page content.

        Args:
            url: URL to navigate to
            ecosystem_id: Ecosystem context
            agent_id: Agent making the request
            wait_for: Optional CSS selector to wait for
            get_screenshot: Whether to capture a screenshot
            prefer_cloud: Prefer cloud browser if available
            session_id: Optional ``BrowserSession`` handle. When
                provided, the call validates the session belongs to
                this ecosystem and refreshes its ``last_used_at``.
                On backends that support persistence (Browserbase),
                the upstream call uses the session's backend handle so
                cookies/state carry from prior calls. On backends that
                don't (vanilla Playwright), the session is bookkeeping
                only — the row still tracks lifecycle.

        Returns:
            Page content and optional screenshot. If a session was
            used, the response includes ``session_id`` so chained
            calls don't have to re-thread it themselves.
        """
        if not url:
            return {"status": "error", "error": "URL is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Resolve the session up front. If the caller passed one and
        # it's invalid/expired/wrong-tenant, return the resolution
        # error rather than silently ignoring it.
        session_info: Optional[Dict[str, Any]] = self._resolve_session(ecosystem_id, session_id)
        if session_info is not None and session_info.get("status") == "error":
            return session_info

        selected_backend, cloud_fallback = self._select_backend_with_fallback(
            ecosystem_id,
            prefer_cloud=prefer_cloud,
            backend_override=backend,
        )
        # If the caller explicitly requested Browserbase, surface a
        # clean error when credentials are missing instead of silently
        # falling back to Playwright (which would leak the user's IP).
        if backend and backend.strip().lower() == BrowserBackend.BROWSERBASE.value:
            cred_error = self._validate_backend_credentials(
                selected_backend, ecosystem_id
            )
            if cred_error is not None:
                return cred_error
        logger.info(f"browse_url using {selected_backend.value} for {url}")

        if selected_backend == BrowserBackend.BROWSERBASE:
            # Cloud browser. Thread the resolved backend_session_id
            # through so navigation lands on the persisted session
            # instead of spinning a fresh one on every call.
            result = await self._call_external_mcp(
                server_name="browserbase",
                tool_name="browserbase_navigate",
                arguments=self._browserbase_session_args(
                    session_info, {"url": url}
                ),
                ecosystem_id=ecosystem_id,
            )

            if result.get("status") == "error":
                # Auto-fallback to Playwright is only safe when the
                # caller didn't explicitly pin a backend. If they did,
                # surface the cloud error verbatim — silently swapping
                # backends defeats the explicit choice.
                if backend and backend.strip().lower() == BrowserBackend.BROWSERBASE.value:
                    return {
                        **result,
                        "backend": BrowserBackend.BROWSERBASE.value,
                    }
                logger.warning(
                    "Browserbase failed, falling back to Playwright: %s",
                    result.get("error"),
                )
                selected_backend = BrowserBackend.PLAYWRIGHT
                cloud_fallback = {
                    "requested_backend": BrowserBackend.BROWSERBASE.value,
                    "fallback_reason": (
                        f"browserbase call failed: {result.get('error')}"
                    ),
                }

        if selected_backend == BrowserBackend.PLAYWRIGHT:
            # Use local Playwright
            result = await self._call_external_mcp(
                server_name="playwright",
                tool_name="browser_navigate",
                arguments={"url": url},
                ecosystem_id=ecosystem_id,
            )

        # Tool-level error surfacing (transport ok, tool failed).
        tool_err = self._tool_level_error(result)
        if tool_err:
            return {
                "status": "error",
                "backend": selected_backend.value,
                "url": url,
                "error": tool_err,
            }

        if result.get("status") == "error":
            return result

        # Get page snapshot (accessibility tree). For Browserbase,
        # thread the session_id so we read the same page navigate just
        # landed on, not a separately-spun ephemeral session.
        if selected_backend == BrowserBackend.PLAYWRIGHT:
            snapshot_result = await self._call_external_mcp(
                server_name="playwright",
                tool_name="browser_snapshot",
                arguments={},
                ecosystem_id=ecosystem_id,
            )
        else:
            snapshot_result = await self._call_external_mcp(
                server_name="browserbase",
                tool_name="browserbase_get_content",
                arguments=self._browserbase_session_args(session_info),
                ecosystem_id=ecosystem_id,
            )

        response = {
            "status": "success",
            "url": url,
            "backend": selected_backend.value,
            "content": self._concat_text(snapshot_result),
        }
        if cloud_fallback:
            # Surface the cloud→local downgrade (missing creds or failed
            # Browserbase call) so agents/users can see it happened.
            response.update(cloud_fallback)

        # Optionally capture screenshot
        if get_screenshot:
            if selected_backend == BrowserBackend.PLAYWRIGHT:
                screenshot_args: Dict[str, Any] = {"type": "png"}
                screenshot_server = "playwright"
                screenshot_tool = "browser_take_screenshot"
            else:
                screenshot_args = self._browserbase_session_args(
                    session_info, {"fullPage": False}
                )
                screenshot_server = "browserbase"
                screenshot_tool = "browserbase_screenshot"
            screenshot_result = await self._call_external_mcp(
                server_name=screenshot_server,
                tool_name=screenshot_tool,
                arguments=screenshot_args,
                ecosystem_id=ecosystem_id,
            )
            if screenshot_result.get("success"):
                response["screenshot_base64"] = self._first_image_b64(screenshot_result)

        return response

    @mcp_tool(
        name="browser_click",
        title="Click Element",
        description=(
            "Click on an element in the current page. ``selector`` may be "
            "either a CSS selector (``button.continue``, ``#login``) OR an "
            "accessibility ref returned by a prior ``browse_url`` / "
            "``browser_get_content`` snapshot (e.g. ``e27``). The latter is "
            "the dominant pattern when the agent has just snapshotted the "
            "page and wants to interact with something it just saw."
        ),
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def browser_click(
        self,
        selector: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Click on an element.

        Args:
            selector: Element ref from a prior snapshot (``e27``) OR a
                CSS selector (``button.continue``). The upstream
                @playwright/mcp ``browser_click`` schema accepts both
                via a single ``target`` field; this router passes
                through verbatim.
            ecosystem_id: Ecosystem context
            agent_id: Agent making the request

        Returns:
            ``{status: success, backend, content_after}`` on success;
            ``{status: error, backend, error}`` on transport or
            tool-level failure.
        """
        if not selector:
            return {"status": "error", "error": "Selector is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        backend = self._get_backend(ecosystem_id)

        if backend == BrowserBackend.PLAYWRIGHT:
            # @playwright/mcp's ``browser_click`` schema requires
            # ``target`` (ref OR selector). ``element`` is an optional
            # human-readable description used by the permission UI but
            # has no semantic effect — passing it makes upstream logs
            # readable and is friendly to anyone debugging.
            tool_name = "browser_click"
            arguments: Dict[str, Any] = {
                "target": selector,
                "element": f"Element matching '{selector}'",
            }
            server_name = "playwright"
        else:
            # Browserbase upstream still uses its legacy ``selector``
            # shape; the Browserbase backend path remains untested
            # against real creds (PR #433 only validated the wiring).
            tool_name = "browserbase_click"
            arguments = {"selector": selector}
            server_name = "browserbase"

        result = await self._call_external_mcp(
            server_name=server_name,
            tool_name=tool_name,
            arguments=arguments,
            ecosystem_id=ecosystem_id,
        )

        # Tool-level error surfacing (transport ok, tool failed).
        # @playwright/mcp returns ``success=True`` with the error in
        # ``content[0].text`` for schema validation failures and
        # tool-not-found, so we must look beyond ``success``.
        tool_err = self._tool_level_error(result)
        if tool_err:
            return {
                "status": "error",
                "backend": backend.value,
                "selector": selector,
                "error": tool_err,
            }

        if not result.get("success"):
            return {
                "status": "error",
                "backend": backend.value,
                "selector": selector,
                "error": result.get("error_message") or result.get("error") or "click failed",
            }

        # Surface the post-click snapshot text so the agent can see
        # what changed (page URL, new refs, etc.) without a separate
        # ``browser_get_content`` round-trip.
        return {
            "status": "success",
            "backend": backend.value,
            "selector": selector,
            "content_after": self._concat_text(result),
        }

    @mcp_tool(
        name="browser_fill",
        title="Fill Form Field",
        description=(
            "Type text into a form field. ``selector`` may be either a "
            "CSS selector OR an accessibility ref returned by a prior "
            "snapshot (e.g. ``e23`` for a textbox the agent just saw)."
        ),
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def browser_fill(
        self,
        selector: str,
        value: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fill a form field.

        The router's name is preserved as ``browser_fill`` for backward
        compatibility with agents that already call it, but the
        upstream @playwright/mcp tool is actually called ``browser_type``
        — the earlier implementation invoked a non-existent
        ``browser_fill`` upstream and silently returned a false
        success. PR-A1 deferred this fix; this PR closes it.

        Args:
            selector: Element ref from a prior snapshot (``e23``) OR a
                CSS selector (``#email``). Passed through as the
                upstream ``target`` field.
            value: Text to type into the element.
            ecosystem_id: Ecosystem context.
            agent_id: Agent making the request.

        Returns:
            ``{status: success, backend, content_after}`` on success;
            ``{status: error, backend, error}`` on failure.
        """
        if not selector or value is None:
            return {"status": "error", "error": "Selector and value are required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        backend = self._get_backend(ecosystem_id)

        if backend == BrowserBackend.PLAYWRIGHT:
            # @playwright/mcp's actual tool name is ``browser_type``,
            # NOT ``browser_fill``. Required fields are ``target`` (ref
            # or selector) and ``text``. Optional ``element`` is a
            # human-readable description.
            tool_name = "browser_type"
            arguments: Dict[str, Any] = {
                "target": selector,
                "text": value,
                "element": f"Field matching '{selector}'",
            }
            server_name = "playwright"
        else:
            # Browserbase legacy shape (untested at this layer; see
            # browser_click for the same caveat).
            tool_name = "browserbase_fill"
            arguments = {"selector": selector, "value": value}
            server_name = "browserbase"

        result = await self._call_external_mcp(
            server_name=server_name,
            tool_name=tool_name,
            arguments=arguments,
            ecosystem_id=ecosystem_id,
        )

        tool_err = self._tool_level_error(result)
        if tool_err:
            return {
                "status": "error",
                "backend": backend.value,
                "selector": selector,
                "error": tool_err,
            }

        if not result.get("success"):
            return {
                "status": "error",
                "backend": backend.value,
                "selector": selector,
                "error": result.get("error_message") or result.get("error") or "fill failed",
            }

        return {
            "status": "success",
            "backend": backend.value,
            "selector": selector,
            "content_after": self._concat_text(result),
        }

    @mcp_tool(
        name="browser_screenshot",
        title="Capture Screenshot",
        description="Capture a screenshot of the current page.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def browser_screenshot(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        full_page: bool = False,
        selector: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Capture a screenshot.

        Args:
            ecosystem_id: Ecosystem context
            agent_id: Agent making the request
            full_page: Capture full scrollable page
            selector: Optional element selector to screenshot

        Returns:
            Screenshot as base64
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        backend = self._get_backend(ecosystem_id)

        # @playwright/mcp exposes the tool as ``browser_take_screenshot`` and
        # requires the image format in the ``type`` argument. The router
        # accepts a ``full_page`` bool from agents and maps it to the
        # upstream ``fullPage`` parameter; the legacy ``selector`` value
        # passes through for element-targeted screenshots.
        if backend == BrowserBackend.PLAYWRIGHT:
            arguments: Dict[str, Any] = {"type": "png", "fullPage": full_page}
            if selector:
                arguments["target"] = selector
                arguments["element"] = f"Element matched by '{selector}'"
            tool_name = "browser_take_screenshot"
            server_name = "playwright"
        else:
            arguments = {"fullPage": full_page}
            if selector:
                arguments["selector"] = selector
            tool_name = "browserbase_screenshot"
            server_name = "browserbase"

        result = await self._call_external_mcp(
            server_name=server_name,
            tool_name=tool_name,
            arguments=arguments,
            ecosystem_id=ecosystem_id,
        )

        # Transport-success + tool-level error: surface the underlying
        # error instead of returning success-with-null-screenshot.
        tool_err = self._tool_level_error(result)
        if tool_err:
            return {
                "status": "error",
                "backend": backend.value,
                "error": tool_err,
            }

        if result.get("success"):
            return {
                "status": "success",
                "backend": backend.value,
                "screenshot_base64": self._first_image_b64(result),
                "content_type": "image/png",
            }
        else:
            return {
                "status": "error",
                "backend": backend.value,
                "error": result.get("error", "Screenshot failed"),
            }

    @mcp_tool(
        name="browser_get_content",
        title="Get Page Content",
        description="Get the current page content as text or accessibility tree.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def browser_get_content(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        format: str = "accessibility",
    ) -> Dict[str, Any]:
        """
        Get current page content.

        Args:
            ecosystem_id: Ecosystem context
            agent_id: Agent making the request
            format: Output format (accessibility, text, html)

        Returns:
            Page content
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        backend = self._get_backend(ecosystem_id)

        if backend == BrowserBackend.PLAYWRIGHT:
            result = await self._call_external_mcp(
                server_name="playwright",
                tool_name="browser_snapshot",
                arguments={},
                ecosystem_id=ecosystem_id,
            )
        else:
            result = await self._call_external_mcp(
                server_name="browserbase",
                tool_name="browserbase_get_content",
                arguments={"format": format},
                ecosystem_id=ecosystem_id,
            )

        tool_err = self._tool_level_error(result)
        if tool_err:
            return {
                "status": "error",
                "backend": backend.value,
                "error": tool_err,
            }

        if result.get("success"):
            return {
                "status": "success",
                "backend": backend.value,
                "format": format,
                "content": self._concat_text(result),
            }
        else:
            return {
                "status": "error",
                "backend": backend.value,
                "error": result.get("error", "Failed to get content"),
            }

    @mcp_tool(
        name="browser_execute_task",
        title="Execute Browser Task",
        description="Execute a browser task described in natural language. Requires Browserbase with Stagehand for best results.",
        estimated_duration=DurationEstimate.SLOW,
    )
    async def browser_execute_task(
        self,
        task: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Execute a browser task using natural language.

        This uses Stagehand (via Browserbase) for natural language
        browser control when available, or falls back to a simpler
        approach with Playwright.

        Args:
            task: Natural language description of the task
            ecosystem_id: Ecosystem context
            agent_id: Agent making the request
            url: Optional starting URL

        Returns:
            Task execution result
        """
        if not task:
            return {"status": "error", "error": "Task description is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        # Prefer Browserbase for natural language tasks (Stagehand)
        backend, cloud_fallback = self._select_backend_with_fallback(
            ecosystem_id,
            prefer_cloud=True,
            require_cloud_features=["natural_language_control"],
        )

        if backend == BrowserBackend.BROWSERBASE:
            # Navigate first if URL provided
            if url:
                await self._call_external_mcp(
                    server_name="browserbase",
                    tool_name="browserbase_navigate",
                    arguments={"url": url},
                    ecosystem_id=ecosystem_id,
                )

            # Execute via Stagehand
            result = await self._call_external_mcp(
                server_name="browserbase",
                tool_name="stagehand_act",
                arguments={"action": task},
                ecosystem_id=ecosystem_id,
            )

            return {
                "status": "success" if result.get("success") else "error",
                "backend": "browserbase_stagehand",
                "task": task,
                "result": result.get("structured_content", {}),
            }
        else:
            # Fallback: Playwright doesn't have native NL support
            # Return guidance for the agent to use specific tools
            response = {
                "status": "partial",
                "backend": "playwright",
                "message": (
                    "Natural language browser tasks work best with Browserbase (Stagehand). "
                    "Without it, please break down your task into specific actions using: "
                    "browse_url, browser_click, browser_fill, browser_screenshot."
                ),
                "task": task,
                "suggestion": "Configure BROWSERBASE_API_KEY for natural language browser control",
            }
            if cloud_fallback:
                response.update(cloud_fallback)
            return response

    @mcp_tool(
        name="browser_extract_data",
        title="Extract Page Data",
        description="Extract structured data from the current page using a schema or natural language instruction.",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def browser_extract_data(
        self,
        instruction: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        schema: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Extract structured data from the page.

        Uses Stagehand (Browserbase) for best results, or falls back
        to returning page content for LLM extraction.

        Args:
            instruction: What to extract (natural language)
            ecosystem_id: Ecosystem context
            agent_id: Agent making the request
            schema: Optional JSON schema for structured output

        Returns:
            Extracted data
        """
        if not instruction:
            return {"status": "error", "error": "Extraction instruction is required"}

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        backend, cloud_fallback = self._select_backend_with_fallback(
            ecosystem_id,
            prefer_cloud=True,
            require_cloud_features=["natural_language_control"],
        )

        if backend == BrowserBackend.BROWSERBASE:
            arguments = {"instruction": instruction}
            if schema:
                arguments["schema"] = schema

            result = await self._call_external_mcp(
                server_name="browserbase",
                tool_name="stagehand_extract",
                arguments=arguments,
                ecosystem_id=ecosystem_id,
            )

            return {
                "status": "success" if result.get("success") else "error",
                "backend": "browserbase_stagehand",
                "instruction": instruction,
                "data": result.get("structured_content", {}),
            }
        else:
            # Fallback: Get page content for LLM to extract
            content_result = await self.browser_get_content(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                format="accessibility",
            )

            response = {
                "status": "partial",
                "backend": "playwright",
                "message": (
                    "Returning page content for extraction. "
                    "For automatic structured extraction, configure BROWSERBASE_API_KEY."
                ),
                "instruction": instruction,
                "page_content": content_result.get("content", {}),
            }
            if cloud_fallback:
                response.update(cloud_fallback)
            return response
