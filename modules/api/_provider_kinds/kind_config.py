"""
Type definitions for the integration provider kind registry.

A ``ProviderKindConfig`` is the complete description of one integration
domain — calendar, email, project, communication, etc. It carries
everything the router factory needs to mint a full FastAPI router with
consistent CRUD shape, the right admin policy, the right masking policy,
and per-kind extension hooks.

Phase 1 of the agent-self-integration plan (see
``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md``) adds an optional
``integration_self`` block that describes how the new ``integration_self``
MCP server should install this kind on a tenant's behalf — what
credentials it needs, whether OAuth runs, which sibling rows are co-written
in the same transaction (e.g. ``ConnectedAccount`` for Google/Microsoft
OAuth kinds), and the ordered state-machine ceremony.

This is a pure data layer — no FastAPI imports, no SQLAlchemy queries.
The factory in ``router_factory.py`` consumes these configs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional, Tuple

from pydantic import BaseModel


class AdminPolicy(str, Enum):
    """Two security policies observed across the existing routers.

    LAX_MEMBERSHIP — any ecosystem member can configure providers of this
    kind. Currently used by calendar / communication / project routers
    (and also the pattern they meant to use but partially miscalled —
    see the latent 2-arg bug documented in the slop remediation plan
    T1.2b).

    STRICT_ADMIN_ROLE — only ecosystem owners and admins can configure.
    Raises 403 for plain members. Currently used by email and integration
    watches.
    """

    LAX_MEMBERSHIP = "lax_membership"
    STRICT_ADMIN_ROLE = "strict_admin_role"


@dataclass(frozen=True)
class SensitiveFieldPolicy:
    """Field-masking policy for ``GET`` responses on provider configs.

    Each kind in production today has its own hand-rolled mask function
    with a slightly different allowlist. This struct generalizes all five
    observed shapes:

    - ``allowlist`` — exact field-name matches always masked
    - ``suffix_match`` — any field whose lowered name ends in one of
      these suffixes is masked (email's hardening pattern)
    - ``substring_match`` — any field whose lowered name contains one of
      these substrings is masked (file_storage's broad pattern)

    A field is masked if it matches any of the three. Callers pass the
    most restrictive policy that's correct for their kind. Email keeps
    its broad suffix-match policy; calendar keeps its tight 4-element
    allowlist.

    Masking rule: ``str(value)`` truncated to ``"first4...last4"``, or
    ``"****"`` for values shorter than 8 characters. Matches the
    behavior of every existing copy of ``_mask_sensitive_config`` so the
    migration in later PRs is byte-equal.
    """

    allowlist: frozenset[str] = field(default_factory=frozenset)
    suffix_match: Tuple[str, ...] = ()
    substring_match: Tuple[str, ...] = ()


# ──────────────────────────────────────────────────────────────────────
# integration_self descriptor types (Phase 1)
# ──────────────────────────────────────────────────────────────────────


class CredentialShapeKind(str, Enum):
    """Shapes a kind's install ceremony can accept.

    The ``integration_self.store_integration_credential`` tool refuses to
    write a value whose shape isn't declared by the kind, so a malformed
    proposal can't smuggle a bot token into a slot expecting an OAuth
    access token.
    """

    API_KEY = "api_key"
    OAUTH_TOKEN = "oauth_token"
    OAUTH_REFRESH_TOKEN = "oauth_refresh_token"
    BOT_TOKEN = "bot_token"
    SIGNING_SECRET = "signing_secret"
    PUBLIC_KEY = "public_key"
    BASIC_AUTH_PASSWORD = "basic_auth_password"
    CLIENT_SECRET = "client_secret"
    SESSION_COOKIE = "session_cookie"
    # Generic catch-all for kinds that use an opaque per-provider shape.
    OPAQUE = "opaque"


@dataclass(frozen=True)
class CredentialShape:
    """One credential slot a kind's install ceremony expects.

    Example for Discord:

    ```yaml
    credential_shapes:
      - kind: bot_token
        slot: bot_token
        required: true
      - kind: public_key
        slot: public_key
        required: true
    ```

    The ``slot`` is the JSONB key under ``provider_config`` where the
    credential lands; ``kind`` says *what kind of secret* it is so the
    capability gate can refuse storing the wrong shape there.
    """

    kind: CredentialShapeKind
    slot: str
    required: bool = True
    # Optional regex / shape hint for client-side display & server-side
    # rejection of obvious-garbage values. Not authoritative — kinds
    # validate via their factory's ``configure()`` call.
    pattern: Optional[str] = None
    description: Optional[str] = None


@dataclass(frozen=True)
class CoWriteDescriptor:
    """A sibling row the kind's install ceremony writes alongside the
    primary ``*Provider`` row, in the same DB transaction.

    Currently the main use is ``ConnectedAccount`` for Google /
    Microsoft OAuth kinds — the primary ``CalendarProvider`` or
    ``EmailProvider`` row carries the per-ecosystem binding, but the
    OAuth account also needs to land in ``ConnectedAccount`` so a
    second kind (e.g. Gmail under the same Google account) can reuse it.

    The state-machine ``provider_created`` transition writes the primary
    row first, then each ``CoWriteDescriptor`` in declaration order.
    Failure of any co-write rolls back the lot.
    """

    # Logical name (e.g. ``"connected_account"``) used in audit /
    # observability events.
    name: str

    # Dotted Python path to the ORM model class for this co-write
    # (e.g. ``"modules.models.ConnectedAccount"``).
    # Resolved at registry-load time.
    model_cls_path: str

    # Fields on the co-write row that uniquely identify it for upsert
    # semantics. If a co-write row already exists matching all of
    # these, it's reused (not duplicated). For ``ConnectedAccount`` this
    # is usually ``["provider_type", "external_account_id"]``.
    dedup_by: Tuple[str, ...] = ()

    # Attribute on the primary ``*Provider`` row that holds the FK back
    # to the co-write row (e.g. ``"connected_account_id"``). Set after
    # the co-write commits so the primary row can link to it. Optional —
    # some co-writes are sibling rows with no link-back.
    link_field_on_primary: Optional[str] = None


@dataclass(frozen=True)
class IntegrationSelfDescriptor:
    """How the ``integration_self`` MCP server installs this kind on a
    tenant's behalf.

    Distinct from the surrounding ``ProviderKindConfig`` fields, which
    drive the existing CRUD-router surface. This block is consumed by
    the new ``integration_self`` server (Phase 1 of
    ``AGENT_SELF_INTEGRATION_PLAN.md``).
    """

    # Master safety gate. False means the kind is registered with the
    # generic registry (so introspection / router-mounting / the existing
    # admin endpoints still work) but ``integration_self.propose_install``
    # refuses to act on it. Phase 1 starts with this False on every kind
    # and opts in per-kind once the install ceremony is verified.
    agent_install_safe: bool = False

    credential_shapes: Tuple[CredentialShape, ...] = ()

    # Key into ``INTEGRATION_OAUTH_CONFIGS`` in
    # ``modules/services/integration_oauth_service.py``. None for kinds
    # that don't do OAuth (Discord, Slack with bot-token-only flow,
    # etc.). When set, the ``initiate_oauth`` / ``complete_oauth`` tools
    # route through this config.
    oauth_config_key: Optional[str] = None

    co_writes: Tuple[CoWriteDescriptor, ...] = ()

    # Ordered state names the kind's install ceremony walks through.
    # Empty tuple = use the default ceremony (proposed → awaiting_creds
    # → credentials_stored → provider_created → binding_created →
    # verified → active). Kinds that need extras (e.g. Discord's
    # ``inbound_routing_configured`` for slash-command sync, email's
    # IMAP polling setup) declare them here.
    install_ceremony: Tuple[str, ...] = ()


@dataclass(frozen=True)
class ExtraEndpoint:
    """Per-kind verbs the factory's CRUD/OAuth/watch surface can't model.

    Examples already in the codebase:
    - Calendar: ``GET /{provider_id}/calendars``,
      ``POST /{provider_id}/freebusy``
    - Project: ``GET /{provider_id}/projects/{project_id}/issues``,
      ``POST /{provider_id}/projects/{project_id}/issues``
    - Email: ``POST /{provider_id}/test-send``

    Each kind YAML declares which extras to mount and points at a
    handler defined in a sibling ``<kind>_extras.py`` module.
    """

    method: str  # "GET" | "POST" | "PUT" | "PATCH" | "DELETE"
    path: str  # FastAPI path under the kind's router prefix
    handler: Callable  # async function with FastAPI-standard signature
    response_model: Optional[type[BaseModel]] = None
    summary: Optional[str] = None
    status_code: Optional[int] = None


@dataclass(frozen=True)
class ProviderKindConfig:
    """Complete description of one integration provider kind.

    Consumed by ``make_provider_router`` to generate the kind's FastAPI
    surface.
    """

    # ──────────────────────────────────────────────────────────────────
    # Identity
    # ──────────────────────────────────────────────────────────────────
    kind: str
    """Stable slug — used in route prefixes, ORM ``provider_type``
    labels, and the kind YAML filename. e.g. ``"calendar"``."""

    display_name: str
    """Human label for the introspection endpoint and UI."""

    description: str
    """One-line description shown in the introspection endpoint."""

    route_prefix: str
    """FastAPI prefix the router is mounted at, e.g.
    ``"/calendar-providers"``. Does NOT include the global ``/api``."""

    tag: str
    """OpenAPI tag for the kind's endpoints."""

    # ──────────────────────────────────────────────────────────────────
    # Persistence (required)
    # ──────────────────────────────────────────────────────────────────
    model_cls: type
    """SQLAlchemy ORM class for the provider row, e.g.
    ``CalendarProvider``."""

    # ──────────────────────────────────────────────────────────────────
    # Schema (required)
    # ──────────────────────────────────────────────────────────────────
    read_schema_cls: type[BaseModel]
    """Pydantic model for ``GET`` responses."""

    create_schema_cls: type[BaseModel]
    """Pydantic model for ``POST`` request bodies."""

    update_schema_cls: type[BaseModel]
    """Pydantic model for ``PUT``/``PATCH`` request bodies."""

    # ──────────────────────────────────────────────────────────────────
    # Persistence (optional)
    # ──────────────────────────────────────────────────────────────────
    binding_model_cls: Optional[type] = None
    """SQLAlchemy ORM class for the agent-binding rows, e.g.
    ``AgentCalendarBinding``. Optional — some kinds don't bind to
    agents."""

    binding_provider_fk_attr: Optional[str] = None
    """Attribute name on the binding model that references this kind's
    provider id, e.g. ``"calendar_provider_id"``. Required if
    ``binding_model_cls`` is set."""

    binding_override_fk_attr: Optional[str] = None
    """Optional override-binding FK attr if the kind supports overrides
    (e.g. ``"provider_override_id"``)."""

    # ──────────────────────────────────────────────────────────────────
    # Policy
    # ──────────────────────────────────────────────────────────────────
    admin_policy: AdminPolicy = AdminPolicy.LAX_MEMBERSHIP
    """Who can configure providers of this kind."""

    sensitive_fields: SensitiveFieldPolicy = field(
        default_factory=SensitiveFieldPolicy,
    )
    """Which fields in ``provider_config`` to mask in ``GET`` responses."""

    # ──────────────────────────────────────────────────────────────────
    # Capabilities (which endpoint groups to mount)
    # ──────────────────────────────────────────────────────────────────
    supports_oauth: bool = False
    """If True, mount ``GET /{id}/oauth/url``, ``POST /{id}/oauth/callback``,
    ``POST /{id}/oauth/refresh``, ``POST /{id}/oauth/disconnect``."""

    supports_watch: bool = False
    """If True, mount watch lifecycle endpoints (``POST /{id}/watch/ensure``,
    ``DELETE /{id}/watch``)."""

    supports_test_connection: bool = False
    """If True, mount ``POST /{id}/test``."""

    declared_capabilities: Tuple[str, ...] = ()
    """Business-level capability slugs this kind exposes — e.g.
    ``("send_email", "send_test_email")`` for email,
    ``("send_message",)`` for communication,
    ``("create_issue", "add_comment", "list_projects")`` for project.

    The capability dispatch service
    (``modules.services.capability_dispatch_service``) uses this list to
    pick the right provider when an agent asks for a capability by
    name, without the agent needing to know which kind to use.

    Distinct from the structural capability flags (``supports_oauth``,
    ``supports_watch``, ``supports_test_connection``) — those describe
    the management surface, ``declared_capabilities`` describes the
    business surface."""

    promote_successor_on_default_delete: bool = True
    """When the deleted provider is the current default for the
    ecosystem, promote an arbitrary other provider to default. Defaults
    to True (matching calendar / email / project behavior).
    Communication providers set this to False because they support
    agent-specific bindings where having no ecosystem-default is the
    expected steady state."""

    # ──────────────────────────────────────────────────────────────────
    # Lifecycle hooks (per-kind extensions)
    # ──────────────────────────────────────────────────────────────────
    on_list: Optional[Callable[..., None]] = None
    """Called for each provider after listing — used by calendar to call
    ``_sync_provider_watch``. Signature: ``(provider, db)``."""

    pre_create: Optional[Callable[..., None]] = None
    """Called immediately after the new ORM row is constructed, before
    ``db.add``. Use this to set derived fields like ``display_name``
    that the schema doesn't carry. Signature: ``(provider, payload, db)``
    where ``payload`` is the validated Pydantic instance."""

    on_create: Optional[Callable[..., None]] = None
    """Called after a new provider row is persisted (so ``provider.id``
    is available). Used by calendar to call
    ``_sync_provider_watch``. Signature: ``(provider, db)``."""

    pre_update: Optional[Callable[..., None]] = None
    """Called after the update payload's fields have been applied to
    the ORM row but before commit. Use this to derive fields from the
    updated values (e.g. recomputing ``display_name`` from a changed
    ``provider_name``). Signature: ``(provider, payload, db)`` where
    ``payload`` is the validated Pydantic instance."""

    on_update: Optional[Callable[..., None]] = None
    """Called after a provider row is updated and committed. Signature:
    ``(provider, db)``."""

    on_delete: Optional[Callable[..., None]] = None
    """Called before a provider row is deleted. Signature:
    ``(provider, db)``."""

    on_oauth_disconnect: Optional[Callable[..., None]] = None
    """Called after ``revoke_token`` succeeds in the OAuth disconnect
    endpoint, before commit. Used by calendar to clear ``sync_enabled``
    / ``sync_error`` / ``last_sync_at`` and re-sync the watch.
    Signature: ``(provider, db)``."""

    # ──────────────────────────────────────────────────────────────────
    # Custom serialization
    # ──────────────────────────────────────────────────────────────────
    extra_serializer: Optional[Callable[..., dict]] = None
    """Optional function that returns a dict of extras to merge into the
    standard envelope. Calendar uses this for ``watch_*`` rollup;
    project uses it for ``binding_count`` / ``dependent_agent_count``.
    Signature: ``(provider, db, ecosystem_id) -> dict``."""

    # ──────────────────────────────────────────────────────────────────
    # OAuth status resolver (kinds where status derives from config)
    # ──────────────────────────────────────────────────────────────────
    oauth_status_resolver: Optional[Callable[..., str]] = None
    """Optional function that overrides ``provider.oauth_status`` based
    on the incoming config (currently used by communication providers
    to detect when a Slack bot token has been pasted into the config).
    Signature: ``(provider_name, provider_config, current_status) -> str``."""

    # ──────────────────────────────────────────────────────────────────
    # Extra endpoints
    # ──────────────────────────────────────────────────────────────────
    extra_endpoints: Tuple[ExtraEndpoint, ...] = ()
    """Per-kind verbs that don't fit the CRUD/OAuth/watch shape."""

    # ──────────────────────────────────────────────────────────────────
    # integration_self descriptor (Phase 1)
    # ──────────────────────────────────────────────────────────────────
    integration_self: Optional[IntegrationSelfDescriptor] = None
    """Optional descriptor consumed by the ``integration_self`` MCP
    server. When None (or when its ``agent_install_safe`` is False), the
    ``integration_self.propose_install`` tool refuses to act on this
    kind even though the kind is registered for the existing CRUD-router
    purposes. See ``docs/plans/AGENT_SELF_INTEGRATION_PLAN.md`` §"Phase 1"."""

    # ──────────────────────────────────────────────────────────────────
    # Validation
    # ──────────────────────────────────────────────────────────────────
    def __post_init__(self) -> None:
        if self.binding_model_cls is not None and self.binding_provider_fk_attr is None:
            raise ValueError(
                f"ProviderKindConfig(kind={self.kind!r}): binding_model_cls is set "
                f"but binding_provider_fk_attr is not. Cannot infer the FK column."
            )
        if not self.kind:
            raise ValueError("ProviderKindConfig.kind must be a non-empty slug")
        if "/" in self.kind or " " in self.kind:
            raise ValueError(
                f"ProviderKindConfig.kind must be slug-safe; got {self.kind!r}"
            )

    def capabilities(self) -> dict[str, Any]:
        """Summary used by the introspection endpoint (PR 5)."""
        return {
            "supports_oauth": self.supports_oauth,
            "supports_watch": self.supports_watch,
            "supports_test_connection": self.supports_test_connection,
            "admin_policy": self.admin_policy.value,
        }
