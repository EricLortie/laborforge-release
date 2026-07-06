#!/usr/bin/env python3
import os
import json
import logging
from logging.handlers import RotatingFileHandler
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Request, HTTPException, Depends
from modules.services.follow_graph_service import FollowGraphError
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

# ─── SQLAlchemy (schema created by Alembic migrations) ──────────────
from modules.database import Base, engine, get_db
# ─── Enhanced Logging and Middleware ───────────────────────────────────────
from modules.log_handlers_utils import StructuredLogger, get_logger
from modules.middleware import setup_middleware

# ─── OpenTelemetry Telemetry ──────────────────────────────────────────────
from modules.telemetry import setup_telemetry
from modules.telemetry.instrumentation import setup_all_instrumentation

# ─── Authentication ───────────────────────────────────────────────────────
from modules.api.auth import current_active_user, current_superuser
from modules.models import User

# ─── Side-effect imports ───────────────────────────────────────────────────
# Importing modules.security.visibility_classifier registers a SQLAlchemy
# Session before_flush event that auto-stamps Summary.extended_data.audit
# on every insert/update, regardless of which of the ten Summary-creation
# call sites was used. Without this import the event handler never
# registers and Summary rows ship without their visibility ceiling, which
# the /discover read-side filter then conservatively drops.
import modules.security.visibility_classifier  # noqa: F401

# ─── Routers ────────────────────────────────────────────────────────
from modules.api.agents         import router as agents_router
from modules.api.agent_consent  import router as agent_consent_router
from modules.api.agent_invitations import router as agent_invitations_router
from modules.api.integration_invites import router as integration_invites_router
from modules.api.tasks          import router as tasks_router
from modules.api.ontology       import router as ontology_router
from modules.api.glossary       import router as glossary_router
from modules.api.skills         import router as skills_router
from modules.api.external_skills import router as external_skills_router
from modules.api.plugins        import router as plugins_router
from modules.api.agent_packages import router as agent_packages_router
from modules.api.donations import router as donations_router
from modules.api.key_pool import router as key_pool_router
from modules.api.payment_gates import router as payment_gates_router
from modules.api.subscriptions import router as subscriptions_router
from modules.api.stripe_webhooks import router as stripe_webhooks_router
from modules.api.prompts       import router as prompts_router
from modules.api.operating_modes import router as operating_modes_router
from modules.api.settings       import router as settings_router
from modules.api.content        import router as content_router
from modules.api.categories     import router as categories_router
from modules.api.collections    import router as collections_router
from modules.api.tools          import router as tools_router
from modules.api.internal_voice import router as internal_voice_router
from modules.api.internal_credentials import router as internal_credentials_router
from modules.api.internal_admin import router as internal_admin_router
from modules.api.internal_summaries import router as internal_summaries_router
from modules.api.internal_seo import router as internal_seo_router
from modules.api.internal_workflow import router as internal_workflow_router
from modules.api.internal_content import router as internal_content_router
from modules.api.internal_vector import router as internal_vector_router
from modules.api.internal_communication import router as internal_communication_router
from modules.api.internal_human_interaction import router as internal_human_interaction_router
from modules.api.internal_conversations import router as internal_conversations_router
from modules.api.ops import router as ops_router
from modules.api.security_scans import router as security_scans_router
from modules.api.credential_rotation import router as credential_rotation_router
from modules.api.conversations  import router as conv_router
from modules.api.admin          import router as admin_router
from modules.api.public_access import admin_router as public_access_admin_router
from modules.api.public_access import ecosystem_router as public_access_ecosystem_router
from modules.api.ecosystems     import router as ecosystems_router
from modules.api.analytics      import router as analytics_router
from modules.api.budget_analytics import router as budget_analytics_router
from modules.api.prometheus_metrics import router as prometheus_metrics_router
from modules.api.scheduler import router as scheduler_router
from modules.api.auth           import router as auth_router
from modules.api.auth_mfa       import router as auth_mfa_router
from modules.api.import_api     import router as import_router
from modules.api.package_analysis import router as package_analysis_router
from modules.api.logging        import router as logging_router
from modules.api.tests          import router as tests_router
from modules.api.vector_db      import router as vector_db_router
from modules.api.batch_importers import router as batch_importers_router
from modules.api.users import router as users_router
from modules.api.file_storage import router as file_storage_router
from modules.api.oauth2 import router as oauth2_router
from modules.api.voice_websocket import router as voice_ws_router
from modules.api.voice_modes import router as voice_modes_router  # Voice mode configuration API
from modules.api.voice_livekit import router as voice_livekit_router  # LiveKit voice sessions
from modules.api.realtime_voice_websocket import router as realtime_voice_ws_router  # Unified realtime voice WebSocket
from modules.api.monitoring_websocket import router as monitoring_ws_router
from modules.api.health_deep import router as health_deep_router  # /api/health/deep (active fail-closed probe)
from modules.api.notifications import router as notifications_router  # Notification REST API
from modules.api.notification_websocket import router as notification_ws_router  # Notification WebSocket
from modules.api.conversation_websocket import router as conversation_ws_router  # Per-conversation live WS
from modules.api.computer_control import router as computer_control_router  # Computer control API + WebSocket
from modules.api.vm_provisioning import router as vm_provisioning_router  # VM provisioning
from modules.api.public import router as public_router
from modules.api.public_seo_html import router as public_seo_html_router
from modules.api.sitemap import router as sitemap_router
from modules.api.llms_full import router as llms_full_router
from modules.api.discover import router as discover_router
from modules.api.search import router as search_router  # Global (spotlight) search
from modules.api.cache import router as cache_router  # Cache management and invalidation
from modules.api.media import router as media_router  # Public media discovery
from modules.api.agent_discovery import router as agent_discovery_router  # Agent presence & discovery
from modules.api.presence import router as presence_router  # Unified human/agent presence
from modules.api.platform_setup import router as platform_setup_router
from modules.api.privacy import router as privacy_router
from modules.api.workflows import router as workflows_router  # Re-enabled with lazy loading
from modules.api.workflow_discovery import router as workflow_discovery_router  # Workflow discovery & fork
from modules.api.workflow_registries import router as workflow_registries_router  # Phase 5: External registries
from modules.api.workflow_gold_standard import router as workflow_gold_standard_router  # Phase 10: Gold standard
from modules.api.memories import router as agent_memories_router  # Phase 2: Long-term memory
from modules.api.memory_consolidation import router as memory_consolidation_router  # Phase 3: Consolidation
from modules.api.mcp_servers import router as mcp_servers_router  # MCP server management
from modules.api.mcp_registry import router as mcp_registry_router  # MCP server registry/discovery
from modules.api.mcp_oauth import router as mcp_oauth_router  # MCP OAuth flows
from modules.api.agent_oauth import router as agent_oauth_router  # Agent external account OAuth
from modules.api.mcp_gateway import router as mcp_gateway_router  # Canonical frontend MCP gateway
from modules.api.secrets_providers import router as secrets_providers_router  # Secrets provider management
from modules.api.credentials import router as credentials_router  # Unified credentials API
from modules.api.capabilities import router as capabilities_router  # Unified capability management
from modules.api.tool_capabilities import router as tool_capabilities_router  # Tool capability-based resolution
from modules.api.packages import router as packages_router  # Package apply/diff operations
from modules.api.video import router as video_router  # Video generation service
from modules.api.video_conversation import router as video_conversation_router  # Video conversation mode
from modules.api.email_providers import router as email_providers_router  # Email provider management
from modules.api.integration_watches import router as integration_watches_router  # Generalized watch platform
from modules.api.email_webhooks import router as email_webhooks_router  # Inbound email webhooks
from modules.api.communication_providers import router as communication_providers_router  # Communication provider management
from modules.api.vault_providers import router as vault_providers_router  # Knowledge vault provider management
from modules.api.communication_webhooks import router as communication_webhooks_router  # Inbound communication webhooks
from modules.api.provider_webhooks import router as provider_webhooks_router  # LLM provider webhooks (OpenRouter broadcast, etc.)
from modules.api.phone_providers import router as phone_providers_router  # Phone provider management + Twilio webhooks/streams
from modules.api.messaging_webhooks import router as messaging_webhooks_router  # Phase 1 universal-messaging inbound webhooks
from modules.api.sso import router as sso_router  # SSO (Single Sign-On) OAuth providers
from modules.api.images import router as images_router  # Unified image serving
from modules.api.ecosystem_images import router as ecosystem_images_router  # Ecosystem branding images
from modules.api.ecosystem_branding import router as ecosystem_branding_router  # AI-powered branding generation
from modules.api.gallery import router as gallery_router  # Image gallery management
from modules.api.database_providers import router as database_providers_router  # Multi-database architecture
from modules.api.calendar_providers import router as calendar_providers_router  # Calendar provider management
from modules.api.messaging_providers import router as messaging_providers_router  # Messaging channels (Telegram/Twilio) — agent→human outbound
from modules.api.social_providers import router as social_providers_router  # Social publishing (Mastodon/...) — outbound syndication accounts
from modules.api.contacts import router as contacts_router  # Contact identity & trust — link/list a user's verified external channels
from modules.api.project_providers import router as project_providers_router  # Project management provider management
from modules.api.integration_providers import router as integration_providers_router  # Integration-provider introspection (PR 6)
from modules.api.campaigns import router as campaigns_router  # Campaign/sprint orchestration
from modules.api.agent_integrations import router as agent_integrations_router  # Agent calendar/project bindings
from modules.api.avatars import router as avatars_router  # Live2D avatar management
from modules.api.visualizer_presets import router as visualizer_presets_router  # Audio visualizer presets
from modules.api.focus_status import router as focus_status_router  # Focus status management
from modules.api.social import router as social_router  # Social feed, posts, reactions
from modules.api.comments import router as comments_router  # Polymorphic comments
from modules.api.reactions import router as reactions_router  # Polymorphic reactions for any entity
from modules.api.rlhf_feedback import router as rlhf_feedback_router  # RLHF feedback on LLM messages
from modules.api.resource_management import router as resource_management_router  # Action points and quotas
from modules.api.hotkeys import router as hotkeys_router  # Configurable keyboard-shortcut bindings
from modules.api.instincts import router as instincts_router  # Instinct gutcheck panel (list + run)
from modules.api.notices import router as notices_router  # Sitewide notices system
from modules.api.onboarding import router as onboarding_router  # Superadmin onboarding (Tier 1)
from modules.api.jobs import router as jobs_router  # Jobs App Store (Job Stacks)
from modules.api.seed_recovery import router as seed_recovery_router  # Seed recovery (LLM retry)
from modules.api.activity_control import router as activity_control_router  # Activity control (kill switch)
from modules.api.seo_metadata import router as seo_metadata_router  # SEO overrides + effective resolution
from modules.api.schema import router as schema_router, public_router as schema_public_router  # Schema visualizer
from modules.api.internal_projects import router as internal_projects_router  # Internal project management
from modules.api.public_projects import router as public_projects_router  # Public project discovery
from modules.api.org_structure import router as org_structure_router  # Organizational structure
from modules.api.membership_roles import router as membership_roles_router  # Ecosystem membership role CRUD
from modules.api.music import router as music_router  # Ambient music streaming sessions

# A2A Protocol (Agent-to-Agent) - Industry standard for AI agent interoperability
# Replaces ADP with the Google/Linux Foundation standard
from modules.protocols.a2a.server import well_known_router as a2a_well_known_router
from modules.protocols.a2a.server import a2a_router

# ActivityPub Federation - Fediverse interoperability
from modules.api.activitypub import router as activitypub_router
from modules.api.activitypub import wellknown_router as ap_wellknown_router
from modules.api.ai_discovery import router as ai_discovery_router

# Federation API - Platform-to-platform communication
from modules.api.federation import router as federation_router

# New Analytics Routers (v0.32.4)
from modules.api.tools_analytics import router as tools_analytics_router  # Tool usage analytics
from modules.api.rag_analytics import router as rag_analytics_router  # RAG system analytics
from modules.api.storage_analytics import router as storage_analytics_router  # File storage analytics
from modules.api.email_analytics import router as email_analytics_router  # Email system analytics
from modules.api.job_execution_analytics import router as job_analytics_router  # Job execution analytics
from modules.api.dashboard import router as dashboard_router  # Pre-computed dashboard snapshots
from modules.api.integrity import router as integrity_router, internal_router as integrity_internal_router
from modules.api.summaries import router as summaries_router
from modules.api.summaries_trigger import router as summaries_trigger_router  # Universal summary system
from modules.api.celery_monitoring import router as celery_monitoring_router  # Celery task monitoring
from modules.api.llm_health import router as llm_health_router  # LLM provider health monitoring
from modules.api.degradation_recovery import router as degradation_recovery_router  # Manual degradation recovery (superuser)
from modules.api.platform_diagnostics import router as platform_diagnostics_router  # Global debug overlay support
from modules.api.timeline import router as timeline_router  # Agent timeline system
from modules.api.activity import router as activity_router  # Unified activity read (/api/activity)
from modules.api.traces import router as traces_router  # Expand a trace (/api/traces/{id})
from modules.api.model_catalog import router as model_catalog_router  # Model catalog (monitoring + reporting)
from modules.api.cost_report import router as cost_report_router  # Unified cost reporting
from modules.api.cost_analytics import router as cost_analytics_router  # Cost analytics dashboard
from modules.api.contextual_artifacts import router as contextual_artifacts_router  # Podcast mode contextual artifacts
from modules.api.external_agents import router as external_agents_router  # External agent integrations (OpenClaw)
from modules.api.external_tools import router as external_tools_router  # External agent tool gateway
from modules.api.claude_code import router as claude_code_router  # Legacy Claude Code route alias
from modules.api.local_coding_agent import router as local_coding_agent_router  # Generic Local Coding Agent integration
from modules.api.local_agents import router as local_agents_router  # Generic local coding agents (Claude Code, Cursor, etc.)
from modules.api.password_gate import router as password_gate_router  # Password gate (public)
from modules.api.admin_password_gate import router as admin_password_gate_router  # Password gate (admin)
from modules.api.custom_fields import router as custom_fields_router  # Custom field definitions & values
from modules.api.osprey import router as osprey_router, internal_router as osprey_internal_router  # Osprey policy integration
from modules.api.sbom import router as sbom_router  # SBOM (CycloneDX) generation
from modules.api.evals import router as evals_router  # Eval pipeline (datasets, runs, results)


# ─── Enhanced Logging Setup ─────────────────────────────────────────────────────────
LOG_DIR  = "logs"
LOG_FILE = os.path.join(LOG_DIR, "app.log")
os.makedirs(LOG_DIR, exist_ok=True)

# Custom formatter that handles both traditional and JSON logs
class DualFormatFormatter(logging.Formatter):
    def format(self, record):
        def _sanitize_for_windows(s: str) -> str:
            """
            Remove characters that cannot be encoded by Windows CP1252.

            This prevents UnicodeEncodeError/UnicodeDecodeError when logs are
            viewed or piped in Windows environments.
            """
            try:
                return s.encode("cp1252", errors="ignore").decode("cp1252")
            except Exception:
                return s

        # If the message is already JSON, return it as-is
        msg = record.getMessage()
        if msg.startswith('{') and msg.endswith('}'):
            try:
                # Validate it's actually JSON
                json.loads(msg)
                return _sanitize_for_windows(msg)
            except (json.JSONDecodeError, ValueError):
                pass
        
        # Otherwise, use traditional formatting
        return _sanitize_for_windows(super().format(record))

# Configure structured logging with dual format support
# CRITICAL: Check if handlers are already attached to prevent duplication during uvicorn startup
# Uvicorn imports the app module multiple times, which would add duplicate handlers
root_logger = logging.getLogger()

# More robust guard: check if our handlers are already attached
_handlers_already_configured = any(
    isinstance(handler, logging.StreamHandler) and 
    isinstance(getattr(handler, 'formatter', None), DualFormatFormatter)
    for handler in root_logger.handlers
)

if not _handlers_already_configured:
    root_logger.handlers.clear()

    file_formatter = DualFormatFormatter("%(asctime)s %(levelname)s %(name)s %(message)s")

    # In Docker, only use console handler (Docker captures stdout)
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(file_formatter)

    # Add database handler for PostgreSQL logging
    # IMPORTANT: In tests we often use SQLite without migrations applied, so the log tables may not exist.
    # Skipping DB logging in TEST_MODE avoids "no such table: log_entries" failures during request handling.
    if os.getenv("TEST_MODE") == "true":
        print("Info: TEST_MODE=true, skipping DatabaseHandler initialization")
    else:
        try:
            # Match Celery/non-API processes: production defaults to ERROR+, dev defaults to WARNING+.
            from modules.log_handlers.bootstrap import attach_database_handler_if_possible
            attach_database_handler_if_possible(level=None, process_name="api")
        except Exception as e:
            print(f"Warning: Could not initialize DatabaseHandler: {e}")
    
    # Add event bus handler for real-time error monitoring
    try:
        from modules.log_handlers.event_bus_handler import EventBusErrorHandler
        event_bus_handler = EventBusErrorHandler()
        event_bus_handler.setLevel(logging.ERROR)
        root_logger.addHandler(event_bus_handler)
    except Exception as e:
        print(f"Warning: Could not initialize EventBusErrorHandler: {e}")

    # Add handlers and set level
    root_logger.addHandler(console_handler)
    root_logger.setLevel(logging.INFO)

    # Reduce known noisy third-party warnings that are not actionable in normal operation.
    # Passlib can emit "(trapped) error reading bcrypt version" when bcrypt>=4 is installed.
    # This does not break hashing, but it clutters reset logs (stderr capture).
    logging.getLogger("passlib").setLevel(logging.ERROR)
    logging.getLogger("passlib.handlers.bcrypt").setLevel(logging.ERROR)
    
    # Set flag to prevent double-configuration (belt and suspenders)
    logging._laborforge_logging_configured = True

# Prevent log propagation issues
root_logger.propagate = False

# Prevent uvicorn from adding duplicate handlers
logging.getLogger("uvicorn").handlers.clear()
logging.getLogger("uvicorn.access").handlers.clear()
logging.getLogger("uvicorn.error").handlers.clear()
logging.getLogger("uvicorn").propagate = True  # Let it use root logger
logging.getLogger("uvicorn.access").propagate = True
logging.getLogger("uvicorn.error").propagate = True

# Initialize structured loggers
api_logger = get_logger("api")
startup_logger = get_logger("startup")

# ─── Optional error aggregator (DSN-gated; no-op without SENTRY_DSN) ─────────
# Additive to the always-on DB funnel (DatabaseHandler -> log_entries) and the
# /monitoring event bus. A local stack with no SENTRY_DSN is unaffected.
try:
    from modules.observability.sentry_init import init_sentry
    init_sentry("api")
except Exception as _sentry_exc:  # never let observability wiring break boot
    print(f"Warning: Sentry init skipped: {_sentry_exc}")

# ─── FastAPI App ───────────────────────────────────────────────────────────
app = FastAPI(
    title="LaborForge API",
    description="CRUD for agent definitions, tasks, memory, content, etc."
)


@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(request: Request, exc: RequestValidationError):
    """
    Log request validation failures (422) with useful context.

    These errors occur before endpoint logic runs, so without this handler
    they can be difficult to diagnose from logs alone.
    """
    body_preview: str = "<unavailable>"
    try:
        raw = await request.body()
        # Keep logs reasonably sized
        body_preview = raw.decode("utf-8", errors="replace")
        if len(body_preview) > 2000:
            body_preview = body_preview[:2000] + "...(truncated)"
    except Exception:
        pass

    logger = logging.getLogger("validation")
    logger.error(
        "Request validation error: %s %s errors=%s body=%s",
        request.method,
        request.url.path,
        exc.errors(),
        body_preview,
    )

    # Preserve FastAPI's default response shape
    return JSONResponse(status_code=422, content={"detail": exc.errors()})


@app.exception_handler(FollowGraphError)
async def follow_graph_exception_handler(request: Request, exc: FollowGraphError):
    """Consistent JSON for follow-graph validation (404 vs disabled vs forbidden)."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": str(exc), "code": exc.code},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Catch-all for otherwise-unhandled server errors (500s).

    FastAPI/Starlette already handle HTTPException and the validation errors
    above; this fires only for genuinely unexpected exceptions. Without it, an
    unhandled error becomes a bare 500 with no *guaranteed* structured capture.
    Here we log every 500 at ERROR with request context (method/path + best-
    effort user/ecosystem) so it lands in the already-wired error funnel:
    DatabaseHandler -> log_entries (queryable via /api/logging) and
    EventBusErrorHandler -> the /monitoring websocket (and Sentry, if a DSN is
    configured). The client only ever sees a generic message — no internals leak.
    """
    user_id = None
    ecosystem_id = None
    try:
        user = getattr(request.state, "user", None)
        user_id = getattr(user, "id", None)
    except Exception:
        pass
    try:
        ecosystem_id = getattr(request.state, "ecosystem_id", None)
    except Exception:
        pass

    logging.getLogger("unhandled").error(
        "Unhandled exception on %s %s (user=%s ecosystem=%s)",
        request.method,
        request.url.path,
        user_id,
        ecosystem_id,
        exc_info=exc,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


# Add proxy headers middleware to respect X-Forwarded-* headers from nginx
# This ensures redirects use the correct protocol (HTTPS) and host
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.datastructures import Headers

class ProxyHeadersMiddleware(BaseHTTPMiddleware):
    """Middleware to respect X-Forwarded-* headers from reverse proxy."""
    async def dispatch(self, request, call_next):
        # Update request scope with forwarded headers
        if "x-forwarded-proto" in request.headers:
            request.scope["scheme"] = request.headers["x-forwarded-proto"]
        if "x-forwarded-host" in request.headers:
            # Use the forwarded host (includes port if present)
            forwarded_host = request.headers["x-forwarded-host"]
            request.scope["server"] = (forwarded_host.split(":")[0], 
                                      int(forwarded_host.split(":")[1]) if ":" in forwarded_host else 443)
        
        response = await call_next(request)
        return response

app.add_middleware(ProxyHeadersMiddleware)

# Add provider health headers middleware for circuit breaker visibility
try:
    from modules.middleware import ProviderHealthHeadersMiddleware
    app.add_middleware(ProviderHealthHeadersMiddleware)
except ImportError:
    pass  # Middleware not available

# Add password gate middleware for site-wide and ecosystem protection
# NOTE: Middleware runs in LIFO order, so this runs FIRST before auth
try:
    from modules.middleware_password_gate import PasswordGateMiddleware
    app.add_middleware(PasswordGateMiddleware)
except ImportError:
    pass  # Middleware not available

# ─── Health / Readiness Checks (No Auth Required) ──────────────────────────
#
# Liveness vs readiness split: ``/health`` is the Docker healthcheck probe
# and must return *fast* (<<10 s, ideally <1 s) on every interval. The prior
# implementation called ``check_migration_status()`` on every probe, which
# walks the alembic script directory and opens a fresh transaction — a
# 10+ s operation under cold caches that exceeded the 10 s healthcheck
# timeout, marking the api unhealthy and cascading "dependency api failed
# to start" errors to every service that depends on api.
#
# Migration status doesn't change while the process is running (we'd need
# a restart to apply new migrations), so it's a *startup* concern, not a
# *liveness* one. The deep check stays available at ``/health/ready`` for
# operators who want it.

@app.get("/health")
async def health_check():
    """
    Fast liveness check for Docker healthchecks and load balancers.

    Returns 200 as long as the process is alive and DB connectivity works.
    Use ``/health/ready`` for the deeper readiness probe that also verifies
    migration status (slower; not suitable for sub-10 s healthcheck timeouts).
    """
    from datetime import datetime, timezone

    try:
        from modules.database import engine
        from modules.database_health import DatabaseHealthCheck

        # Lightweight connectivity check only — opens a single connection,
        # runs SELECT 1, releases. Sub-100 ms under normal load.
        health_check = DatabaseHealthCheck(engine)
        conn_result = health_check.check_database_connectivity()

        if not conn_result.get("connected"):
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unhealthy",
                    "service": "LaborForge API",
                    "reason": "database_unavailable",
                    "message": conn_result.get("message", "Database connection failed"),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            )

        return {
            "status": "healthy",
            "service": "LaborForge API",
            "database": "connected",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    except Exception as e:
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "service": "LaborForge API",
                "error": str(e),
            },
        )


@app.get("/health/ready")
async def health_ready():
    """
    Deep readiness probe. Validates connectivity AND migration status.

    Migration status is read through the module-level TTL cache (30 s by
    default — see ``database_health.cached_check_migration_status``). The
    underlying alembic script walk is 10+ s cold and ~500 ms warm; without
    the cache, parallel probes from orchestrators and dashboards compound
    and trip the 30 s probe timeout. Migration state only changes on
    process restart or explicit ``alembic upgrade``, so a short TTL is safe.

    Use ``/health`` (liveness) for sub-10 s Docker healthchecks. Use this
    endpoint from operator tooling, deploy gates, and integrity checks.
    """
    from datetime import datetime, timezone

    try:
        from modules.database import engine
        from modules.database_health import DatabaseHealthCheck, MigrationStatus

        health_check = DatabaseHealthCheck(engine)

        conn_result = health_check.check_database_connectivity()
        if not conn_result.get("connected"):
            return JSONResponse(
                status_code=503,
                content={
                    "status": "unhealthy",
                    "service": "LaborForge API",
                    "reason": "database_unavailable",
                    "message": conn_result.get("message", "Database connection failed"),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            )

        migration_result = health_check.cached_check_migration_status()
        migration_status = migration_result.get("status", MigrationStatus.ERROR)

        # PENDING is treated as OK for flexibility (matches prior /health
        # behavior — allows the api to start even if some migrations haven't
        # been applied yet).
        if migration_status not in (
            MigrationStatus.UP_TO_DATE,
            MigrationStatus.PENDING,
        ):
            return JSONResponse(
                status_code=503,
                content={
                    "status": "not_ready",
                    "service": "LaborForge API",
                    "reason": "migrations_required",
                    "message": migration_result.get("message", "Database migrations required"),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            )

        return {
            "status": "ready",
            "service": "LaborForge API",
            "database": "connected",
            "migrations": migration_status.value if hasattr(migration_status, "value") else str(migration_status),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    except Exception as e:
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "service": "LaborForge API",
                "error": str(e),
            },
        )


@app.get("/.well-known/mcp.json")
async def platform_mcp_server_card():
    """
    Platform-level MCP Server Card (MCP 2026 roadmap alignment).

    Aggregates every MCP server visible at the platform level so clients
    can discover the full surface without iterating DNS names. Each entry
    points at the per-server well-known URL for the detailed card.

    Spec reference: the 2026 MCP transport roadmap introduces Server Cards
    at /.well-known/mcp.json for pre-connection capability discovery. See
    https://blog.modelcontextprotocol.io/posts/2025-12-19-mcp-transport-future/

    Intentionally unauthenticated — the payload is public metadata
    (no credentials, no tool schemas, just names/URLs/counts).
    """
    from datetime import datetime, timezone
    from modules.database import SessionLocal
    from modules.models import MCPServerInstance, MCPDiscoveredTool

    db = SessionLocal()
    try:
        # Only platform-level instances (ecosystem_id IS NULL) and only
        # healthy/enabled ones. Tenant-scoped instances are discovered via
        # the tenant's own /api/mcp-registry endpoint.
        instances = db.query(MCPServerInstance).filter(
            MCPServerInstance.ecosystem_id.is_(None),
            MCPServerInstance.enabled.is_(True),
        ).all()

        servers = []
        for inst in instances:
            defn = inst.definition
            config = inst.connection_config if isinstance(inst.connection_config, dict) else {}
            tool_count = db.query(MCPDiscoveredTool).filter(
                MCPDiscoveredTool.server_instance_id == inst.id,
                MCPDiscoveredTool.enabled.is_(True),
            ).count()
            server_url = config.get("url")
            # Derive well-known URL: strip /mcp/ (or any trailing path) and
            # land at the server root. Both the per-server card endpoint and
            # the 2026 spec target /.well-known/mcp.json at the host root,
            # not nested under the protocol path.
            well_known_url: Optional[str] = None
            if server_url:
                from urllib.parse import urlparse, urlunparse
                parsed = urlparse(server_url)
                well_known_url = urlunparse(
                    parsed._replace(path="/.well-known/mcp.json", params="", query="", fragment="")
                )
            servers.append({
                "name": defn.name if defn else f"server_{inst.id}",
                "display_name": getattr(defn, "display_name", None),
                "description": getattr(defn, "description", None),
                "url": server_url,
                "well_known": well_known_url,
                "transport": config.get("transport"),
                "status": inst.status,
                "tool_count": tool_count,
            })

        return {
            "platform": "laborforge",
            "primitives": {
                "tools": True,
                "resources": True,
                "prompts": False,
                "logging": True,
            },
            "capabilities": {
                "tools": {"listChanged": True},
                "resources": {"listChanged": True, "subscribe": False},
            },
            "transports": ["streamable-http", "sse"],
            "auth": {
                "schemes": ["bearer", "internal-jwt"],
                "tenancy_header": "X-Ecosystem-ID",
            },
            "servers": servers,
            "server_count": len(servers),
            "primitives_per_request": True,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
    finally:
        db.close()


@app.get("/ready")
async def readiness_check():
    """
    Detailed readiness check for Kubernetes/orchestration systems.

    This is more thorough than /health and includes MCP tool availability.
    Use this endpoint to verify the API is fully ready to handle requests.
    """
    from datetime import datetime, timezone

    checks = {
        "database": {"status": "unknown"},
        "migrations": {"status": "unknown"},
        "mcp_tools": {"status": "unknown"},
        "openclaw": {"status": "unknown"},
    }
    all_ready = True

    try:
        # Database connectivity
        from modules.database import engine
        from modules.database_health import DatabaseHealthCheck, MigrationStatus

        health_check = DatabaseHealthCheck(engine)
        conn_result = health_check.check_database_connectivity()

        if conn_result.get("connected"):
            checks["database"] = {"status": "ready", "message": "Connected"}
        else:
            checks["database"] = {"status": "not_ready", "message": conn_result.get("message")}
            all_ready = False

        # Migration status — cached (30 s TTL) so high-frequency orchestration
        # probes don't compound the 10+ s alembic walk.
        migration_result = health_check.cached_check_migration_status()
        migration_status = migration_result.get("status", MigrationStatus.ERROR)

        if migration_status == MigrationStatus.UP_TO_DATE:
            checks["migrations"] = {"status": "ready", "message": "Up to date"}
        elif migration_status == MigrationStatus.PENDING:
            checks["migrations"] = {
                "status": "warning",
                "message": f"{len(migration_result.get('pending_migrations', []))} pending",
            }
        else:
            checks["migrations"] = {"status": "not_ready", "message": migration_result.get("message")}
            all_ready = False

        # MCP tools availability
        try:
            from modules.database import SessionLocal
            from modules.models import MCPDiscoveredTool

            db = SessionLocal()
            try:
                tool_count = db.query(MCPDiscoveredTool).filter(MCPDiscoveredTool.enabled == True).count()
                if tool_count > 0:
                    checks["mcp_tools"] = {"status": "ready", "count": tool_count}
                else:
                    checks["mcp_tools"] = {"status": "warning", "message": "No tools discovered yet", "count": 0}
            finally:
                db.close()
        except Exception as e:
            checks["mcp_tools"] = {"status": "not_ready", "message": str(e)}

        # OpenClaw integration status (optional, doesn't affect overall readiness)
        try:
            from modules.services.openclaw_health_service import openclaw_health_service

            openclaw_report = await openclaw_health_service.check_health()
            openclaw_status = openclaw_report.status.value

            if openclaw_report.is_healthy:
                checks["openclaw"] = {
                    "status": "ready",
                    "provider_status": openclaw_status,
                    "can_route_messages": True,
                    "model": openclaw_report.details.get("model", "unknown"),
                }
            elif openclaw_report.can_route_messages:
                checks["openclaw"] = {
                    "status": "warning",
                    "provider_status": openclaw_status,
                    "can_route_messages": True,
                    "message": openclaw_report.message,
                }
            elif openclaw_status == "not_configured":
                checks["openclaw"] = {
                    "status": "skipped",
                    "provider_status": openclaw_status,
                    "can_route_messages": False,
                    "message": "OpenClaw not installed (optional)",
                }
            else:
                checks["openclaw"] = {
                    "status": "warning",
                    "provider_status": openclaw_status,
                    "can_route_messages": False,
                    "message": openclaw_report.message,
                }
            # Note: OpenClaw is optional - doesn't affect overall readiness
        except Exception as e:
            checks["openclaw"] = {
                "status": "skipped",
                "message": f"Check failed: {e}",
                "can_route_messages": False,
            }

        status_code = 200 if all_ready else 503
        return JSONResponse(
            status_code=status_code,
            content={
                "ready": all_ready,
                "service": "LaborForge API",
                "checks": checks,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        )

    except Exception as e:
        return JSONResponse(
            status_code=503,
            content={
                "ready": False,
                "service": "LaborForge API",
                "error": str(e),
            },
        )

# ─── Setup Enhanced Middleware ────────────────────────────────────────────────────────
setup_middleware(app)


def _validate_production_security_baseline() -> None:
    """
    Fail fast in production when critical security invariants are not met.

    Fail-closed: an unset/unknown ENVIRONMENT is treated as production (see
    modules/security/environment.py), and a deployment that claims development
    while carrying production-only configuration refuses to boot.
    """
    from modules.security.environment import is_production
    from modules.security.production_boot_assertion import assert_production_safety

    # Env classification, fingerprint cross-check, bypass/dev-module/marker
    # absence, dev-default secret detection, required-secret presence/length,
    # and SECRETS_PROVIDER=gcp importability.
    assert_production_safety(component="api")

    if not is_production():
        return

    # Validate internal JWT secret is configured at startup (not first request).
    from modules.api.internal_auth import get_internal_jwt_secret

    get_internal_jwt_secret()

    # Validate guest session signing secret is configured at startup.
    from modules.security.guest_sessions import GuestSessionConfig

    GuestSessionConfig.get_signing_key()

    # Validate encryption configuration is properly set for production.
    from modules.encryption import validate_encryption_config

    validate_encryption_config()


# ─── Mount Routers ───────────────────────────────────────────────────────────
# Note: only mount API routes under /api to avoid accidentally exposing admin/auth routes
app.include_router(tests_router)
app.include_router(workflows_router)  # Re-enabled with lazy loading
app.include_router(workflow_discovery_router)  # Workflow discovery & fork
app.include_router(workflow_registries_router)  # Phase 5: External workflow registries
app.include_router(workflow_gold_standard_router)  # Phase 10: Gold standard (testing, approval, self-healing)

# ─── Startup: init all DBs + seed agents ───────────────────────────────────────
@app.on_event("startup")
def on_startup():
    """Initialize the application on startup"""
    global api_logger
    
    # Initialize logging
    api_logger = get_logger("api")
    startup_logger = get_logger("startup")

    try:
        startup_logger.info("Starting LaborForge API...")

        # Production hardening checks (fail-fast).
        _validate_production_security_baseline()
        startup_logger.info("[OK] Production security baseline validated")
        
        # Initialize OpenTelemetry telemetry
        try:
            setup_telemetry()
            startup_logger.info("[OK] OpenTelemetry telemetry initialized")
        except Exception as e:
            startup_logger.warning(f"[!] OpenTelemetry setup failed: {e}")

        # Enable auto-instrumentation for FastAPI, SQLAlchemy, HTTPX, Redis
        try:
            setup_all_instrumentation(app)
            startup_logger.info("[OK] OpenTelemetry auto-instrumentation enabled")
        except Exception as e:
            startup_logger.warning(f"[!] Auto-instrumentation setup failed: {e}")

        # Check database health (migrations, connectivity, schema)
        # This ensures the database is properly migrated before starting
        try:
            from modules.database import engine
            from modules.database_health import check_database_health_on_startup
            
            is_healthy = check_database_health_on_startup(
                engine=engine,
                strict_mode=False,  # Set to True in production for fail-fast behavior
                required_tables=["users", "ecosystems", "agents", "conversations"]
            )
            
            if is_healthy:
                startup_logger.info("[OK] Database health check passed")
            else:
                startup_logger.warning(
                    "[!] Database health check found issues. "
                    "The API will start, but you may encounter errors. "
                    "Run 'docker exec laborforge-dev-api-1 alembic upgrade head' to fix."
                )
        except Exception as e:
            startup_logger.warning(f"[!] Database health check failed: {e}")
        
        # Start MCP capability-change notification subscriber. Invalidates
        # local tool caches when tools/resources change elsewhere in the
        # fleet. Safe no-op if redis is unavailable.
        try:
            from modules.mcp.notifications import start_invalidation_subscriber
            start_invalidation_subscriber()
            startup_logger.info("[OK] MCP notification subscriber started")
        except Exception as e:
            startup_logger.warning(f"[!] MCP notification subscriber failed to start: {e}")

        # Configure LiteLLM to drop unsupported parameters
        # This prevents errors when different models have different parameter support
        try:
            import litellm
            litellm.drop_params = True
            litellm.modify_params = True
            startup_logger.info("[OK] LiteLLM configured for provider compatibility")
        except Exception as e:
            startup_logger.warning(f"[!] Could not configure LiteLLM compatibility defaults: {e}")
        
        # Initialize system bootstrap (vector store, content, provider registry)
        try:
            from runtime.bootstrap import init_system
            init_system()
            startup_logger.info("[OK] System bootstrap completed")
        except Exception as e:
            startup_logger.warning("[WARNING] System bootstrap failed: %s", e)

        # Sync platform tasks to database (enables per-ecosystem schedule overrides)
        try:
            from modules.services.task_registration_service import sync_platform_tasks_on_startup
            result = sync_platform_tasks_on_startup()
            startup_logger.info(f"[OK] Platform tasks synced: {result.get('created', 0)} created, "
                               f"{result.get('updated', 0)} updated, {result.get('total_tasks', 0)} total")
        except Exception as e:
            startup_logger.warning(f"[!] Platform task sync failed: {e}")

        # Gemini now uses direct API - no patching needed
        startup_logger.info("[OK] Gemini using direct API - no patching required")
        
        # Initialize centralized concurrency configuration (before other services)
        try:
            from modules.concurrency_config import initialize_concurrency_config, get_concurrency_config
            config = initialize_concurrency_config()
            startup_logger.info(f"[OK] Concurrency config initialized: profile={config.profile_name}, "
                               f"llm_sem={config.llm_semaphore_limit}, langgraph={config.langgraph_max_concurrency}")
        except Exception as e:
            startup_logger.warning(f"[!] Concurrency config initialization failed: {e}")
        
        # Initialize LLM concurrency manager (semaphore for local Ollama workflows)
        try:
            from modules.providers.llm_concurrency import initialize_llm_concurrency
            initialize_llm_concurrency()
            startup_logger.info("[OK] LLM concurrency manager initialized")
        except Exception as e:
            startup_logger.warning(f"[!] LLM concurrency manager initialization failed: {e}")
        
        # Install LiteLLM prefix guard with priority control
        # This wraps ALL litellm calls (including ChatLiteLLM from LangChain)
        # to enforce priority-based concurrency control
        try:
            from modules.providers.litellm_prefix_guard import install_prefix_guard, get_guard_status
            install_prefix_guard()
            status = get_guard_status()
            startup_logger.info(
                f"[OK] LiteLLM prefix guard installed: "
                f"priority_control={status['priority_control_enabled']}, "
                f"wrapped_functions={len(status['wrapped_functions'])}"
            )
        except Exception as e:
            startup_logger.warning(f"[!] LiteLLM prefix guard installation failed: {e}")

        # Defensive patch for litellm 1.81.12's ollama_chat function-calling
        # transform_response. Guards against ``AttributeError: 'str' object
        # has no attribute 'get'`` when an ollama model in JSON +
        # function-call mode returns a content string instead of a dict.
        # Streaming chat in the API hits this same code path.
        try:
            from modules.providers.litellm_ollama_chat_patch import install_ollama_chat_patch
            install_ollama_chat_patch()
            startup_logger.info("[OK] LiteLLM ollama_chat patch installed")
        except Exception as e:
            startup_logger.warning(
                f"[!] LiteLLM ollama_chat patch installation failed: {e}"
            )

        # Install LiteLLM cost callback. Captures every litellm.completion call
        # — including the ones LangChain's ChatLiteLLM makes directly — as a
        # UnifiedCostRecord. Without this, agent LLM spend is invisible.
        try:
            from modules.providers.litellm_cost_callback import install_cost_callback, is_installed
            install_cost_callback()
            startup_logger.info(f"[OK] LiteLLM cost callback installed: {is_installed()}")
        except Exception as e:
            startup_logger.warning(f"[!] LiteLLM cost callback installation failed: {e}")
        
        # Setup LangGraph checkpointer and notification system
        import asyncio
        from modules.conversations.checkpointer import setup_checkpointer
        from modules.conversations.execution_limiter import initialize_conversation_limiter
        
        def _setup_background_services():
            async def _runner():
                try:
                    # Setup LangGraph checkpointer tables
                    try:
                        await setup_checkpointer()
                        startup_logger.info("[OK] LangGraph checkpointer initialized")
                    except Exception as e:
                        startup_logger.warning(f"[!] Checkpointer setup warning: {e}")
                    
                    # Initialize conversation execution limiter (from centralized config)
                    try:
                        initialize_conversation_limiter()  # Uses concurrency config
                        from modules.concurrency_config import get_concurrency_config
                        cc = get_concurrency_config()
                        startup_logger.info(f"[OK] Conversation execution limiter initialized (max {cc.conversation_max_concurrent} concurrent)")
                    except Exception as e:
                        startup_logger.warning(f"[!] Failed to initialize conversation limiter: {e}")
                    
                    # Setup notification event subscribers (was never initialized before!)
                    try:
                        from modules.services.notification_service import setup_notification_event_subscribers
                        await setup_notification_event_subscribers()
                        startup_logger.info("[OK] Notification event subscribers initialized")
                    except Exception as e:
                        startup_logger.warning(f"[!] Failed to setup notification subscribers: {e}")

                    # Start the workflow execution queue processor so async
                    # external/API workflow triggers do real background work.
                    try:
                        from modules.workflows.queue_processor import start_queue_processor
                        await start_queue_processor()
                        startup_logger.info("[OK] Workflow queue processor started")
                    except Exception as e:
                        startup_logger.warning(f"[!] Failed to start workflow queue processor: {e}")

                    # Bootstrap the platform chat rooms + MonitoringEventBus → chat
                    # bridge. Idempotent — safe across restarts. The hourly self-heal
                    # beat task re-runs the seeder if anything drifts.
                    try:
                        from modules.services.platform_chat.bootstrap import (
                            abootstrap_platform_chat,
                        )
                        result = await abootstrap_platform_chat()
                        startup_logger.info(
                            "[OK] Platform chat bootstrapped: "
                            f"rooms_created={result.get('seed', {}).get('rooms_created', 0)}, "
                            f"rooms_existing={result.get('seed', {}).get('rooms_existing', 0)}, "
                            f"bridge={result.get('bridge', {}).get('running', False)}"
                        )
                    except Exception as e:
                        startup_logger.warning(f"[!] Platform chat bootstrap failed: {e}")

                except Exception as e:
                    startup_logger.error(f"[ERROR] Background services startup failed: {e}", exc_info=True)
                    raise
                    
            try:
                loop = asyncio.get_running_loop()
                task = loop.create_task(_runner())
                # Add error callback to catch exceptions
                def _handle_task_exception(t):
                    try:
                        t.result()  # This will raise the exception if one occurred
                    except Exception as e:
                        startup_logger.error(f"Background services task failed: {e}", exc_info=True)
                task.add_done_callback(_handle_task_exception)
            except RuntimeError:
                # No running loop (e.g., during pytest) – start synchronously
                async def _sync_setup():
                    await setup_checkpointer()
                    initialize_conversation_limiter(max_concurrent=3)
                    
                    # Setup notification subscribers
                    try:
                        from modules.services.notification_service import setup_notification_event_subscribers
                        await setup_notification_event_subscribers()
                    except Exception as e:
                        startup_logger.warning(f"Failed to setup notification subscribers: {e}")

                    try:
                        from modules.workflows.queue_processor import start_queue_processor
                        await start_queue_processor()
                    except Exception as e:
                        startup_logger.warning(f"Failed to start workflow queue processor: {e}")
                        
                asyncio.run(_sync_setup())

        # Initialize background services
        _setup_background_services()
        
        # MCP catalog warmup is handled by the background sync loop after API startup.
        # Celery Beat continues periodic refreshes, but startup health no longer waits
        # on an extra one-shot discovery task.
        startup_logger.info("[OK] MCP warmup will run asynchronously after API startup")
        
        # Log Celery info
        startup_logger.info("=" * 70)
        startup_logger.info("CELERY TASK SYSTEM")
        startup_logger.info("=" * 70)
        startup_logger.info("Status: [OK] Active (all scheduled tasks run via Celery)")
        startup_logger.info("Workers: Scale with 'docker compose scale worker=N'")
        startup_logger.info("Monitoring: http://localhost:5555 (Flower UI)")
        startup_logger.info("Logs: docker logs -f worker-1 | worker-2")
        startup_logger.info("=" * 70)
        
        # Initialize MCP (Model Context Protocol) system
        try:
            from modules.mcp import initialize_mcp_client_manager
            from modules.mcp.background_sync import start_background_sync
            
            async def _init_mcp():
                try:
                    await initialize_mcp_client_manager()
                    startup_logger.info("MCP client manager initialized")
                    await start_background_sync()
                    startup_logger.info("MCP background sync started")
                except Exception as e:
                    startup_logger.warning(f"MCP initialization failed: {e}")
            
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(_init_mcp())
            except RuntimeError:
                asyncio.run(_init_mcp())
        except Exception as e:
            startup_logger.warning(f"Failed to initialize MCP system: {e}")

        # NOTE: External agent providers (OpenClaw, federation, etc.) are lazily initialized
        # when first accessed via get_external_agent_client(). The configuration is loaded
        # from imports/system/external_agents.yaml on demand.

        # Bootstrap the trusted Local Coding Agent registration. This enables
        # local coding runtimes (claude-code, cursor, etc.) to call platform
        # APIs for diagnostics, smoke tests, and platform-maintenance work.
        #
        # The CLI's `lf reset` flow also runs this synchronously as one of
        # its final steps — that's the primary path. This startup-time async
        # task is the fallback for ``docker compose up`` without a reset
        # (and as a self-heal for the rare case where the CLI step didn't
        # complete). Delay reduced from 60 s → 15 s in PR #255: long enough
        # for the DB to be ready, short enough that operators don't hit a
        # "no agent yet" window when running smoke tests immediately.
        try:
            from modules.tasks.local_coding_agent_tasks import bootstrap_local_coding_agent_on_startup

            asyncio.create_task(bootstrap_local_coding_agent_on_startup(delay_seconds=15))
            startup_logger.info("[OK] Local Coding Agent bootstrap task scheduled (15s delay)")
        except Exception as e:
            startup_logger.warning(f"[!] Local Coding Agent bootstrap scheduling failed: {e}")

        # Initialize credential cache system
        # Start invalidation subscriber and schedule preloading
        try:
            from modules.services.credential_preloader import (
                preload_active_ecosystems,
                start_cache_invalidation_subscriber,
            )

            # Start pub/sub subscriber for cross-container cache invalidation
            start_cache_invalidation_subscriber()
            startup_logger.info("[OK] Credential cache invalidation subscriber started")

            # Schedule credential preloading after delay (allows DB to stabilize)
            asyncio.create_task(preload_active_ecosystems(delay_seconds=10))
            startup_logger.info("[OK] Credential cache preload scheduled (10s delay)")
        except Exception as e:
            startup_logger.warning(f"[!] Credential cache initialization failed: {e}")

        # Initialize seeding tasks on startup using unified manager
        try:
            from modules.startup_hooks import startup_seeding_tasks
            startup_logger.info("Initializing unified seeding tasks...")
            asyncio.create_task(startup_seeding_tasks())
            startup_logger.info("Unified seeding tasks initialization started")
        except Exception as e:
            startup_logger.warning(f"Failed to initialize unified seeding tasks: {e}")

        # Proactively populate the MCP tool discovery cache for any enabled
        # server instance that doesn't have tools yet. Without this, discovery
        # is lazy (fires on the first per-agent tool request), which on a
        # fresh boot means:
        #   - The MCPDiscoveredTool table stays empty until the first agent
        #     actually requests tools
        #   - System agents log `[TOOL_DISCOVERY_EMPTY_SYSTEM_AGENT]` warnings
        #     because they check tools on startup before any user request
        #   - The reset CLI's metrics step reads 0 from the table and the
        #     summary printout misleads operators into thinking no tools
        #     are seeded (when actually the 47 MCP containers are healthy
        #     and just haven't been polled yet)
        #   - The external-agent gateway returns 0 tools for the first few
        #     requests until lazy discovery catches up
        # The hook itself is designed to be safely idempotent: it skips
        # instances that already have tools and respects the seeding gate
        # so it doesn't race with a fresh seed. Toggleable via
        # `DISABLE_STARTUP_MCP_DISCOVERY=1` for dev cases where the
        # background sync would interfere with manual debugging.
        try:
            from modules.startup_hooks import startup_mcp_tool_discovery
            startup_logger.info("Scheduling MCP tool discovery startup sweep...")
            asyncio.create_task(startup_mcp_tool_discovery())
            startup_logger.info("MCP tool discovery sweep scheduled")
        except Exception as e:
            startup_logger.warning(f"Failed to schedule MCP tool discovery startup sweep: {e}")

        # Register built-in BEFORE_LLM_CALL ambient-context contributors
        # (curator, etc.). Idempotent and synchronous — runs before the
        # first request so the first LLM call already sees fresh context.
        try:
            from modules.startup_hooks import register_default_execution_hooks
            register_default_execution_hooks()
        except Exception as e:
            startup_logger.warning(f"Failed to register default execution hooks: {e}")
        
        # NOTE: Legacy post-boot debate scheduling has been removed.
        # Multi-agent debates now use the supervised-group conversation type.
        # Supervised-group turns are executed by modules/conversations/graph_executor.py.

        startup_logger.info("SUCCESS: LaborForge API startup completed - database operations handled externally")
        
    except Exception as e:
        startup_logger.log_error(e, {"context": "startup_initialization"})
        raise

# ─── Root Dashboard ────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    try:
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            lines = f.readlines()
        recent = "".join(lines[-50:])
    except Exception as e:
        recent = f"WARNING: Could not read logs: {e}"

    html = f"""<!DOCTYPE html>
<html lang="en">
  <head><meta charset="UTF-8"/><title>LaborForge Dashboard</title></head>
  <body>
    <h1>LaborForge Dashboard</h1>
    <ul>
      <li><a href="/docs" target="_blank">📄 API Docs</a></li>
      <li><a href="/agents" target="_blank">🤖 Agents CRUD (UI)</a></li>
      <li><a href="/health" target="_blank">Health Check</a></li>
      <li><a href="http://localhost:7860" target="_blank">🎛️ Gradio UI</a></li>
      <li><a href="http://localhost:3000" target="_blank">💻 React UI</a></li>
    </ul>
    <details><summary><strong>🗒️ Recent Logs</strong></summary><pre>{recent}</pre></details>
  </body>
</html>"""
    return HTMLResponse(content=html)

# ─── Mount UI‐facing routers at root paths ─────────────────────────────────
app.include_router(agents_router)        # /agents
app.include_router(agent_consent_router) # /agents (consent endpoints)
app.include_router(operating_modes_router)  # /operating-modes (Capability A / A9 read surface)
app.include_router(tasks_router)         # /tasks
app.include_router(ontology_router)      # /ontology (Knowledge graph)
app.include_router(glossary_router)      # /glossary (Vocabulary/definitions)
app.include_router(skills_router)        # /skills (Reusable prompt templates)
app.include_router(external_skills_router)  # /skills/external (External skill registries)
app.include_router(plugins_router)       # /plugins (tenant plugin upload/list/approve)
app.include_router(donations_router)      # /donations (Donation management)
app.include_router(key_pool_router)       # /key-pool (Donated LLM key pool — public intake/status)
app.include_router(payment_gates_router)  # /payment-gates (Pay-gate acknowledge/cancel/status)
app.include_router(subscriptions_router)  # /subscriptions (Subscription management)
app.include_router(stripe_webhooks_router)  # /webhooks/stripe (Stripe webhook handlers)
app.include_router(agent_memories_router) # /agent-memories (Phase 2: Long-term memory)
app.include_router(memory_consolidation_router) # /memory-consolidation (Phase 3: Consolidation)
app.include_router(content_router)       # /content
app.include_router(collections_router)   # /collections (Studio layer)
app.include_router(tools_router)         # /tools
app.include_router(tool_capabilities_router)  # /tool-capabilities
app.include_router(conv_router)          # /conversations
#
# IMPORTANT: Do not mount admin/auth routers without the /api prefix.
# The /api-prefixed mounts below are the canonical public surface.
#
app.include_router(analytics_router)      # /analytics
app.include_router(prometheus_metrics_router)  # /metrics
# (auth_router is mounted under /api below)
app.include_router(import_router)        # /import
app.include_router(logging_router)        # /logs
app.include_router(vector_db_router)      # /vector_db
app.include_router(batch_importers_router)      # /batch-importers
app.include_router(users_router)          # /users
app.include_router(voice_ws_router)       # /voice
app.include_router(internal_voice_router) # /internal/voice
app.include_router(internal_credentials_router)  # /internal/credentials
app.include_router(video_router)          # /video
app.include_router(video_conversation_router)  # /video-conversation
app.include_router(avatars_router)        # /avatars
app.include_router(focus_status_router)   # /focus-status
app.include_router(social_router)         # /api/social (posts, comments, reactions)
app.include_router(comments_router)       # /api/comments (polymorphic comments)
app.include_router(reactions_router)      # /api/reactions (polymorphic reactions)
app.include_router(rlhf_feedback_router)  # /api/rlhf (RLHF feedback on LLM messages)
app.include_router(agent_discovery_router)  # /api/discovery (agent presence & discovery)
app.include_router(presence_router)       # /api/presence (human/agent online status)
app.include_router(security_scans_router) # /security (MCP security scanning)
app.include_router(music_router)          # /music (Ambient music streaming)


# ─── Also mount all API routers under /api ─────────────────────────────────
app.include_router(agents_router,        prefix="/api")
app.include_router(agent_consent_router, prefix="/api")  # /api/agents (consent)
app.include_router(operating_modes_router, prefix="/api")  # /api/operating-modes (A9 read surface)
app.include_router(tasks_router,         prefix="/api")
app.include_router(ontology_router,      prefix="/api")
app.include_router(glossary_router,      prefix="/api")
app.include_router(skills_router,        prefix="/api")
app.include_router(external_skills_router, prefix="/api")  # /api/skills/external (External skill registries)
app.include_router(plugins_router,       prefix="/api")  # /api/plugins (tenant plugin upload/list/approve)
app.include_router(agent_packages_router, prefix="/api")  # /api/agent-packages (Agent package export/import)
app.include_router(packages_router,       prefix="/api")  # /api/packages (Package apply/diff operations)
app.include_router(donations_router,     prefix="/api")  # /api/donations (Donation management)
app.include_router(key_pool_router,      prefix="/api")  # /api/key-pool (Donated LLM key pool — the donate form's path)
app.include_router(payment_gates_router, prefix="/api")  # /api/payment-gates (Pay-gate acknowledge/cancel/status)
app.include_router(subscriptions_router, prefix="/api")  # /api/subscriptions (Subscription management)
app.include_router(stripe_webhooks_router, prefix="/api")  # /api/webhooks/stripe (Stripe webhooks)
app.include_router(settings_router,      prefix="/api")
app.include_router(content_router,       prefix="/api")
app.include_router(collections_router,   prefix="/api")  # /api/collections (Studio layer)
app.include_router(categories_router,    prefix="/api")
app.include_router(tools_router,         prefix="/api")
app.include_router(tool_capabilities_router, prefix="/api")  # /api/tool-capabilities
app.include_router(conv_router,          prefix="/api")
app.include_router(admin_router,          prefix="/api")
app.include_router(public_access_admin_router, prefix="/api")
app.include_router(public_access_ecosystem_router, prefix="/api")
app.include_router(package_analysis_router, prefix="/api")  # /api/admin/packages/analyze
app.include_router(analytics_router,      prefix="/api")
app.include_router(budget_analytics_router, prefix="/api")  # /api/budget-analytics
app.include_router(auth_router,           prefix="/api")
app.include_router(auth_mfa_router)  # /api/auth/mfa (MFA management - prefix in router)
app.include_router(ecosystems_router,     prefix="/api")
app.include_router(security_scans_router, prefix="/api")  # /api/security (MCP security scanning)
app.include_router(credential_rotation_router, prefix="/api")  # /api/credential-rotation (API key rotation)

# Dev-only: Local Test Login (cookie-based dev auth sessions).
# Production images should not include `modules/dev/`.
if (os.getenv("ENVIRONMENT") or "").strip().lower() == "development":
    try:
        import importlib.util

        # `modules/dev/` is intentionally dev-only and may be absent (e.g. prod images,
        # or dev setups that don't use the local auth bypass). Don't crash or spam logs.
        if importlib.util.find_spec("modules.dev.local_auth") is not None:
            from modules.dev.local_auth import router as local_dev_auth_router

            app.include_router(local_dev_auth_router, prefix="/api")
    except Exception as e:
        startup_logger.warning("Dev local auth router not available: %s", e)
app.include_router(sso_router,             prefix="/api")  # /api/sso (SSO OAuth providers)
app.include_router(import_router,         prefix="/api")
app.include_router(logging_router,         prefix="/api")
app.include_router(scheduler_router, prefix="/api/scheduler")
app.include_router(vector_db_router, prefix="/api")
app.include_router(batch_importers_router, prefix="/api/batch-importers")
app.include_router(users_router, prefix="/api/users")
app.include_router(file_storage_router, prefix="/api/file-storage")  # Re-enabled
app.include_router(vault_providers_router, prefix="/api")
app.include_router(oauth2_router, prefix="/api")  # /api/oauth
app.include_router(voice_ws_router, prefix="/api")  # /api/voice
app.include_router(voice_modes_router, prefix="/api")  # /api/voice-modes (voice mode configuration)
app.include_router(voice_livekit_router, prefix="/api")  # /api/voice/livekit (LiveKit voice sessions)
app.include_router(realtime_voice_ws_router, prefix="/api")  # /api/voice/realtime (unified realtime voice WebSocket)
app.include_router(monitoring_ws_router, prefix="/api")  # /api/monitoring (WebSocket)
app.include_router(model_catalog_router, prefix="/api")  # /api/model-catalog
app.include_router(health_deep_router, prefix="/api")  # /api/health/deep (active deep probe)
app.include_router(cost_report_router, prefix="/api")  # /api/cost-report
app.include_router(cost_analytics_router, prefix="/api")  # /api/cost-analytics
app.include_router(notifications_router)  # /api/notifications (REST API - prefix in router)
app.include_router(notification_ws_router, prefix="/api")  # /api/ws/notifications (WebSocket)
app.include_router(conversation_ws_router, prefix="/api")  # /api/ws/conversations/{id} (per-conv live WS)
app.include_router(computer_control_router)  # /api/computer-control (REST + WebSocket)
app.include_router(vm_provisioning_router, prefix="/api")  # /api/vm (VM provisioning)
app.include_router(notices_router)  # /api/notices (Sitewide notices system - prefix in router)
app.include_router(internal_voice_router, prefix="/api")  # /api/internal/voice
app.include_router(internal_credentials_router, prefix="/api")  # /api/internal/credentials
app.include_router(internal_admin_router, prefix="/api")  # /api/internal/admin
app.include_router(internal_summaries_router, prefix="/api")  # /api/internal/summaries
app.include_router(internal_seo_router, prefix="/api")  # /api/internal/seo
app.include_router(internal_workflow_router, prefix="/api")  # /api/internal/workflow
app.include_router(internal_content_router, prefix="/api")  # /api/internal/content
app.include_router(internal_vector_router, prefix="/api")  # /api/internal/vector
app.include_router(internal_communication_router, prefix="/api")  # /api/internal/communication
app.include_router(internal_human_interaction_router, prefix="/api")  # /api/internal/human-interaction
app.include_router(internal_conversations_router, prefix="/api")  # /api/internal/conversations
app.include_router(mcp_servers_router, prefix="/api")  # /api/mcp-servers
app.include_router(mcp_registry_router)  # /api/mcp-registry (MCP server discovery/registry)
app.include_router(mcp_oauth_router)  # /api/mcp/oauth (MCP OAuth flows)
app.include_router(agent_oauth_router)  # /api/agents/{id}/oauth (Agent external account OAuth)
app.include_router(mcp_gateway_router, prefix="/api")  # /api/mcp/{server}/*
app.include_router(secrets_providers_router)  # /api/secrets-providers (secrets storage management)
app.include_router(credentials_router, prefix="/api")  # /api/credentials (unified credentials API)
app.include_router(resource_management_router, prefix="/api")  # /api/resource-management (action points, quotas)
app.include_router(hotkeys_router, prefix="/api")  # /api/hotkeys (configurable keyboard shortcuts)
app.include_router(instincts_router, prefix="/api")  # /api/instincts (gutcheck panel: list + run)
app.include_router(activity_control_router, prefix="/api")  # /api/activity-control (effective gating state)
app.include_router(seo_metadata_router, prefix="/api")  # /api/seo-metadata
app.include_router(capabilities_router, prefix="/api")  # /api/capabilities
app.include_router(video_router, prefix="/api")  # /api/video
app.include_router(video_conversation_router, prefix="/api")  # /api/video-conversation
app.include_router(public_router)  # /api/public (no additional prefix - already in router)
app.include_router(discover_router)  # /api/discover (auth-aware content discovery)
app.include_router(search_router)  # /api/search (global spotlight search)
app.include_router(media_router)  # /api/public/media (public media discovery)
app.include_router(public_seo_html_router)  # /discover* HTML shell with OG/Twitter tags
app.include_router(sitemap_router)  # /sitemap.xml + /sitemap-{section}.xml (dynamic, from catalog)
app.include_router(llms_full_router)  # /llms-full.txt (dynamic explanatory companion to /llms.txt)
app.include_router(cache_router, prefix="/api")  # /api/cache (cache management and invalidation)
app.include_router(platform_setup_router, prefix="/api/setup")  # Platform setup status (no auth required)
app.include_router(privacy_router)  # /api/privacy (ecosystem/agent privacy settings)
app.include_router(email_providers_router, prefix="/api")  # /api/email-providers (email provider management)
app.include_router(integration_watches_router, prefix="/api")  # /api/integration-watches (generalized watch platform)
app.include_router(email_webhooks_router, prefix="/api")  # /api/webhooks/email (inbound email webhooks)
app.include_router(communication_providers_router, prefix="/api")  # /api/communication-providers
app.include_router(communication_webhooks_router, prefix="/api")  # /api/webhooks/communication
app.include_router(provider_webhooks_router, prefix="/api")  # /api/webhooks/openrouter (LLM provider telemetry)
app.include_router(phone_providers_router, prefix="/api")  # /api/phone/* (phone providers, bindings, webhooks, streams)
app.include_router(messaging_webhooks_router)  # /api/messaging/webhooks/* (Phase 1 inbound — router carries its own /api prefix)
app.include_router(images_router, prefix="/api/images")  # /api/images (unified image serving)
app.include_router(ecosystem_images_router, prefix="/api/ecosystems")  # /api/ecosystems/{id}/logo, /cover-photo
app.include_router(gallery_router, prefix="/api")  # /api/gallery (image gallery management)
app.include_router(ecosystem_branding_router, prefix="/api/ecosystems")  # /api/ecosystems/{id}/generate-branding
app.include_router(database_providers_router, prefix="/api")  # /api/database-providers (multi-database architecture)
app.include_router(calendar_providers_router, prefix="/api")  # /api/calendar-providers (calendar integrations)
app.include_router(messaging_providers_router, prefix="/api")  # /api/messaging-providers (Telegram/Twilio outbound channels)
app.include_router(social_providers_router, prefix="/api")  # /api/social-providers (Mastodon/... outbound syndication accounts)
app.include_router(contacts_router, prefix="/api")  # /api/contacts (verified external contact channels)
app.include_router(project_providers_router, prefix="/api")  # /api/project-providers (project management integrations)
app.include_router(integration_providers_router, prefix="/api")  # /api/integration-providers (kind introspection — PR 6)
app.include_router(internal_projects_router, prefix="/api")  # /api/internal-projects (internal project management)
app.include_router(public_projects_router, prefix="/api")  # /api/public/projects (public project discovery)
app.include_router(campaigns_router, prefix="/api")  # /api/campaigns (campaign/sprint orchestration)
app.include_router(org_structure_router, prefix="/api")  # /api/org (organizational structure)
app.include_router(membership_roles_router, prefix="/api")  # /api/org/membership-roles (membership role CRUD)
app.include_router(agent_integrations_router, prefix="/api")  # /api/agent-integrations (agent calendar/project bindings)
app.include_router(avatars_router, prefix="/api")  # /api/avatars (Live2D avatar management)
app.include_router(visualizer_presets_router)  # /api/visualizer-presets (audio visualizer presets - prefix in router)
app.include_router(music_router, prefix="/api")  # /api/music (ambient music streaming sessions)
app.include_router(focus_status_router, prefix="/api")  # /api/focus-status (focus status management)
app.include_router(agent_memories_router, prefix="/api")  # /api/memories (long-term memory)
app.include_router(memory_consolidation_router, prefix="/api")  # /api/memory-consolidation
app.include_router(prompts_router, prefix="/api")  # /api/prompts (prompt template management)
app.include_router(federation_router)  # /api/federation/v1 (platform-to-platform communication)
app.include_router(a2a_well_known_router)  # /.well-known/agent.json (A2A Agent Card discovery)
app.include_router(a2a_router)  # /a2a/v1 (A2A Protocol - external agent gateway, replaces ADP)

# ActivityPub Federation (Fediverse interoperability)
app.include_router(ap_wellknown_router, prefix="/.well-known")  # /.well-known/webfinger, /.well-known/nodeinfo
app.include_router(activitypub_router, prefix="/ap")  # /ap/agents/{slug}, /ap/posts/{id}, etc.

# AI-agent discovery (GPT Action manifest + public OpenAPI)
app.include_router(ai_discovery_router, prefix="/.well-known")  # /.well-known/ai-plugin.json, /.well-known/openapi.json

# Ops API (cloud/launcher operations)
# Always mount the router so callers get a useful 404 "Ops API disabled" response when off.
# The endpoints remain hard-gated by CLOUD_OPS_ENABLE and an Ops API key.
app.include_router(ops_router, prefix="/api")

# New Analytics Routers (v0.32.4)
app.include_router(tools_analytics_router)  # /api/tools/stats (tool usage analytics)
app.include_router(rag_analytics_router)  # /api/rag/stats (RAG system analytics)
app.include_router(storage_analytics_router)  # /api/storage/stats (file storage analytics)
app.include_router(email_analytics_router)  # /api/email/stats (email system analytics)
app.include_router(job_analytics_router, prefix="/api")  # /api/job-analytics (job execution analytics)
app.include_router(dashboard_router)  # /api/dashboard/snapshot (pre-computed dashboard)
app.include_router(integrity_router)  # /api/integrity (system integrity checks)
app.include_router(integrity_internal_router)  # /api/integrity/internal (internal services)
app.include_router(seed_recovery_router)  # /api/seed/recovery (LLM task retry)
app.include_router(summaries_router)  # /api/summaries (universal summary system)
app.include_router(summaries_trigger_router)  # /api/summaries/trigger (manual summarization triggers)
app.include_router(celery_monitoring_router, prefix="/api")  # /api/celery/* (Celery task monitoring)
app.include_router(llm_health_router, prefix="/api/monitoring")  # /api/monitoring/llm-health (LLM provider health)
app.include_router(degradation_recovery_router, prefix="/api/degradation")  # /api/degradation/manual-recover
app.include_router(platform_diagnostics_router, prefix="/api")  # /api/platform/* (Debug overlay diagnostics)
app.include_router(timeline_router, prefix="/api")  # /api/timeline (Agent timeline system)
app.include_router(activity_router)  # /api/activity (unified activity read; router carries its own prefix)
app.include_router(traces_router)  # /api/traces/{id} (expand a trace; router carries its own prefix)
app.include_router(onboarding_router, prefix="/api")  # /api/onboarding (superadmin onboarding)
app.include_router(jobs_router, prefix="/api")  # /api/jobs/*, /api/ecosystems/*/jobs/*, /api/agents/*/jobs
app.include_router(contextual_artifacts_router, prefix="/api")  # /api/contextual-artifacts (podcast mode)
app.include_router(schema_router)  # /api/schema/* (Schema visualizer - superuser)
app.include_router(schema_public_router)  # /api/public/schema (Schema visualizer - public)
app.include_router(external_agents_router, prefix="/api")  # /api/external-agents (OpenClaw, etc.)
# The external-agent TOOL GATEWAY (/api/external/tools/*) is the runtime
# surface external agents call to execute tools. It has NO broad-access
# behavior of its own — every request is authenticated and authorized
# against a specific ExternalAgentAccess row (hashed token, optional
# token_expires_at + allowed_ip_ranges, Redis rate limits, interaction-mode
# gating, explicit MCP-server allowlist, category perms, tool_policy
# allow/deny, Osprey risk gate, full audit trail). It is therefore safe to
# expose in prod and is mounted UNCONDITIONALLY. Prod integrations are
# provisioned as least-privilege ExternalAgentAccess rows — see
# modules.services.prod_integration_agent_service / `lf agent provision`.
app.include_router(external_tools_router)  # /api/external/tools/* (External agent tool gateway — prod-safe, per-row secured)

# The local-coding-agent BOOTSTRAP surfaces, by contrast, MINT a
# broad-access admin-tier token (all categories, all MCP servers) whose
# threat model assumes a controlled dev box. They stay dev/local-only:
#   - /api/local-coding-agent and /api/claude-code (legacy alias) expose
#     the bootstrap endpoint that mints the broad-access token
#   - /api/local-agents is the generic registration endpoint backing them
# The bootstrap function itself ALSO refuses in prod (see
# modules.services.local_coding_agent_registration_service.bootstrap_local_coding_agent),
# but skipping include_router here means these endpoints don't exist at
# all in prod — they 404 cleanly instead of returning a structured
# refusal, and there's no attack surface for credential-stealing
# attempts on a misconfigured prod deploy. The tool gateway above remains
# mounted so prod ExternalAgentAccess rows can actually execute tools.
from modules.mcp_environment_profiles import get_current_environment as _get_env
_lf_env = _get_env()
if _lf_env != "prod":
    app.include_router(local_coding_agent_router)  # /api/local-coding-agent (Generic Local Coding Agent integration)
    app.include_router(claude_code_router)  # /api/claude-code (Claude Code integration - legacy)
    app.include_router(local_agents_router)  # /api/local-agents (Generic local coding agents)
    api_logger.info("[ROUTING] local-coding-agent bootstrap routers registered (env=%s)", _lf_env)
else:
    api_logger.info(
        "[ROUTING] local-coding-agent bootstrap routers SKIPPED in prod. "
        "Routes /api/local-coding-agent, /api/claude-code, /api/local-agents "
        "will return 404. The /api/external/tools/* gateway IS mounted; "
        "provision prod integrations as least-privilege ExternalAgentAccess "
        "rows via `lf agent provision`."
    )
app.include_router(agent_invitations_router, prefix="/api")  # /api/agent-invitations (External agent invitations)
app.include_router(integration_invites_router, prefix="/api")  # /api/integration-invites (int_* tokens for integration_self.accept_invite — Phase 1 of AGENT_SELF_INTEGRATION_PLAN.md)
app.include_router(password_gate_router)  # /api/password-gate (password protection - public)
app.include_router(admin_password_gate_router)  # /api/admin/password-gate (password protection - admin)
app.include_router(custom_fields_router, prefix="/api")  # /api/custom-fields (dynamic custom fields)
app.include_router(osprey_router)  # /api/osprey (policy integration)
app.include_router(osprey_internal_router)  # /api/osprey/internal (verdict ingest bridge)
app.include_router(sbom_router, prefix="/api")  # /api/ecosystems/{id}/sbom, /api/admin/platform/sbom
app.include_router(evals_router, prefix="/api")  # /api/evals/* (eval pipeline)


# ─── Log Statistics for Dashboard ───────────────────────────────────────────
@app.get("/api/logs/stats", tags=["logs"])
def get_log_statistics(user: User = Depends(current_superuser)):
    """Get log statistics for the dashboard"""
    try:
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            lines = f.readlines()
        
        # Parse log lines to count errors, warnings, etc.
        total_errors = 0
        total_warnings = 0
        total_info = 0
        recent_errors = []
        
        for line in lines[-100:]:  # Check last 100 lines
            if "ERROR" in line:
                total_errors += 1
                # Extract error info for recent errors
                if len(recent_errors) < 5:
                    try:
                        # Simple parsing - in real app would use proper log parsing
                        parts = line.split()
                        if len(parts) >= 4:
                            timestamp = f"{parts[0]} {parts[1]}"
                            message = " ".join(parts[3:])
                            recent_errors.append({
                                "timestamp": timestamp,
                                "level": "ERROR",
                                "message": message[:100] + "..." if len(message) > 100 else message,
                                "error_type": "unknown_error"
                            })
                    except:
                        pass
            elif "WARNING" in line:
                total_warnings += 1
            elif "INFO" in line:
                total_info += 1
        
        # Calculate simple metrics
        total_lines = len(lines)
        error_rate = total_errors / max(total_lines, 1)
        
        # Calculate real average response time from performance logs
        avg_response_time = 0
        performance_entries = 0
        total_response_time = 0
        
        for line in lines:
            try:
                log_data = json.loads(line.strip())
                # Look for performance entries with duration data
                if log_data.get('level', 20) == 20:  # INFO level
                    message = log_data.get('message', '')
                    if 'Performance:' in message and 'GET' in message:
                        # Extract duration from log data
                        duration = log_data.get('duration_ms')
                        if duration:
                            try:
                                response_time = float(duration)
                                total_response_time += response_time
                                performance_entries += 1
                            except (ValueError, TypeError):
                                continue
            except (json.JSONDecodeError, KeyError):
                continue
        
        if performance_entries > 0:
            avg_response_time = total_response_time / performance_entries
        else:
            # Fallback to a reasonable estimate if no performance data
            avg_response_time = 250  # 250ms as a reasonable default
        
        return {
            "total_errors": total_errors,
            "total_warnings": total_warnings,
            "total_info": total_info,
            "recent_errors": recent_errors,
            "performance_metrics": {
                "avg_response_time": avg_response_time,
                "total_requests": total_lines,
                "error_rate": error_rate
            }
        }
    except Exception as e:
        api_logger.log_error(e, {"context": "log_statistics"})
        return {
            "total_errors": 0,
            "total_warnings": 0,
            "total_info": 0,
            "recent_errors": [],
            "performance_metrics": {
                "avg_response_time": 0,
                "total_requests": 0,
                "error_rate": 0
            }
        }

@app.get("/api/logs/debug", tags=["logs"])
def debug_logs(user: User = Depends(current_superuser)):
    """Debug endpoint to see raw log file contents"""
    try:
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            lines = f.readlines()
        
        # Return the last 10 lines for debugging
        return {
            "total_lines": len(lines),
            "last_10_lines": lines[-10:],
            "log_file_path": LOG_FILE
        }
    except Exception as e:
        return {"error": str(e), "log_file_path": LOG_FILE}

@app.get("/api/logs/entries", tags=["logs"])
def get_log_entries(limit: int = 100, user: User = Depends(current_superuser)):
    """Get structured log entries for the logging dashboard"""
    try:
        log_entries = []
        entry_counter = 0  # Use a counter for unique IDs
        invalid_entries = 0  # Track invalid entries
        
        try:
            with open(LOG_FILE, "r", encoding="utf-8") as f:
                # Read the file in chunks from the end
                f.seek(0, 2)  # Go to end of file
                file_size = f.tell()
                
                # Start from the end and work backwards
                chunk_size = 8192  # 8KB chunks
                position = file_size
                lines_found = 0
                buffer = ""
                
                while position > 0 and lines_found < limit * 2:  # Get extra lines to account for filtering
                    # Calculate how much to read
                    read_size = min(chunk_size, position)
                    position -= read_size
                    
                    # Seek to position and read chunk
                    f.seek(position)
                    chunk = f.read(read_size)
                    buffer = chunk + buffer
                    
                    # Process complete lines from the end
                    lines = buffer.split('\n')
                    buffer = lines[0]  # Keep incomplete line in buffer
                    
                    # Process lines from end to beginning
                    for line in reversed(lines[1:]):
                        if lines_found >= limit * 2:
                            break
                            
                        line = line.strip()
                        if not line:
                            continue
                        
                        try:
                            # Try to parse as pure JSON first (structured logging)
                            log_data = json.loads(line)
                            
                            # Skip detailed context entries that are meant for modal popups only
                            if log_data.get("type") == "detailed_context":
                                continue
                            
                            # Extract fields from structured log
                            timestamp = log_data.get("timestamp", "")
                            level = log_data.get("level", "INFO")
                            # Prioritize error_message over message for better error display
                            message = log_data.get("error_message", log_data.get("message", ""))
                            logger = log_data.get("logger", "")
                            
                            # Validate timestamp
                            if timestamp:
                                try:
                                    # Try to parse the timestamp to ensure it's valid
                                    from datetime import datetime, timezone
                                    dt = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                                    # Reformat to ensure consistency
                                    timestamp = dt.isoformat()
                                except (ValueError, TypeError):
                                    # If timestamp is invalid, skip this entry
                                    invalid_entries += 1
                                    continue
                            else:
                                # If no timestamp, skip this entry
                                invalid_entries += 1
                                continue
                            
                            # Convert numeric level to string if needed
                            if isinstance(level, int):
                                level_map = {
                                    10: "DEBUG",
                                    20: "INFO", 
                                    30: "WARNING",
                                    40: "ERROR",
                                    50: "CRITICAL"
                                }
                                level = level_map.get(level, "INFO")
                            elif isinstance(level, str):
                                level = level.upper()
                            else:
                                level = "INFO"
                            
                            # Extract additional context
                            request_id = log_data.get("request_id")
                            
                            # Handle nested status_code in response_info
                            status_code = log_data.get("status_code")
                            if status_code is None and "response_info" in log_data:
                                status_code = log_data["response_info"].get("status_code")
                            
                            # Extract duration from duration_ms
                            duration = log_data.get("duration_ms")
                            
                            # Extract category from error_type
                            category = log_data.get("error_type")
                            
                            # Extract enhanced fields
                            log_id = log_data.get("log_id")
                            has_details = log_data.get("has_details", False)
                            event_type = log_data.get("event_type")
                            user_id = log_data.get("user_id")
                            ecosystem_id = log_data.get("ecosystem_id")
                            agent_id = log_data.get("agent_id")
                            conversation_id = log_data.get("conversation_id")
                            session_id = log_data.get("session_id")
                            provider = log_data.get("provider")
                            model = log_data.get("model")
                            
                            # Create a unique ID using timestamp and counter
                            unique_id = log_id or f"json_{entry_counter}_{timestamp.replace(':', '').replace('.', '')}"
                            
                            entry = {
                                "id": unique_id,
                                "log_id": log_id,
                                "has_details": has_details,
                                "timestamp": timestamp,
                                "level": level,
                                "message": message,
                                "logger": logger,
                                "request_id": request_id,
                                "status_code": status_code,
                                "duration": duration,
                                "category": category,
                                "event_type": event_type,
                                "user_id": user_id,
                                "ecosystem_id": ecosystem_id,
                                "agent_id": agent_id,
                                "conversation_id": conversation_id,
                                "session_id": session_id,
                                "provider": provider,
                                "model": model,
                                "context": log_data  # Include full context for detailed view
                            }
                            
                            log_entries.append(entry)
                            entry_counter += 1
                            lines_found += 1
                            
                        except (json.JSONDecodeError, KeyError, ValueError):
                            # Skip invalid JSON entries
                            invalid_entries += 1
                            continue
                
                # Reverse to get chronological order
                log_entries.reverse()
                
                # Limit to requested number
                log_entries = log_entries[:limit]
                
        except Exception as e:
            print(f"Error reading log file: {e}")
            return {"data": []}
        
        return {"data": log_entries}
        
    except Exception as e:
        print(f"Error in get_log_entries: {e}")
        return {"data": []}

@app.delete("/api/logs/clear", tags=["logs"])
def clear_logs(user: User = Depends(current_superuser)):
    """Clear all log entries"""
    try:
        # Clear the log file
        with open(LOG_FILE, "w", encoding="utf-8") as f:
            f.write("")
        return {"message": "Logs cleared successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to clear logs: {str(e)}")

@app.post("/api/logs/clean", tags=["logs"])
def clean_logs(user: User = Depends(current_superuser)):
    """Clean invalid log entries from the log file"""
    try:
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            lines = f.readlines()
        
        cleaned_lines = []
        invalid_count = 0
        
        for line in lines:
            line = line.strip()
            if not line:
                continue
            
            # Try to parse as JSON
            try:
                log_data = json.loads(line)
                timestamp = log_data.get("timestamp", "")
                
                # Validate timestamp
                if timestamp:
                    try:
                        from datetime import datetime, timezone
                        dt = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                        # If timestamp is valid, keep the line
                        cleaned_lines.append(line)
                    except (ValueError, TypeError):
                        # Invalid timestamp, skip this line
                        invalid_count += 1
                        continue
                else:
                    # No timestamp, skip this line
                    invalid_count += 1
                    continue
                    
            except json.JSONDecodeError:
                # Not JSON, try to parse as traditional log
                parts = line.split()
                if len(parts) >= 4:
                    try:
                        date_str = f"{parts[0]} {parts[1]}"
                        from datetime import datetime, timezone
                        dt = datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S")
                        # If timestamp is valid, keep the line
                        cleaned_lines.append(line)
                    except ValueError:
                        # Invalid timestamp, skip this line
                        invalid_count += 1
                        continue
                else:
                    # Invalid format, skip this line
                    invalid_count += 1
                    continue
        
        # Write back the cleaned lines
        with open(LOG_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(cleaned_lines))
        
        return {
            "message": f"Logs cleaned successfully",
            "kept_entries": len(cleaned_lines),
            "removed_entries": invalid_count
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to clean logs: {str(e)}")

# ─── Stubbed RAG Retrieval ─────────────────────────────────────────────────
class RetrievalQuery(BaseModel):
    query: str
    k:     int

@app.post("/api/retrieve", response_model=List[Dict[str, Any]])
def retrieve_endpoint(q: RetrievalQuery):
    # TODO: hook up your vector-store here
    return []


