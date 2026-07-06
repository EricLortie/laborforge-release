"""Credential shape registry.

``UnifiedCredentialService`` stores credentials as encrypted blobs in
``ecosystem_secrets``. The encryption layer is shape-agnostic — it just
encrypts bytes. Historically this has meant credential shape was
implicit: "if the key is ``api:openai:api_key`` it holds a string", "if
the key is ``oauth:bluesky:metadata`` it holds a JSON dict with specific
fields". Anyone storing credentials had to know the convention by
reading other code.

That implicit-shape model is enough for the two original credential
types (API key, OAuth token). It is **not** enough once tenants start
installing publishing capabilities that authenticate against web UIs:

  - Substack: ``username + password``, no API at all
  - Bluesky: app password (effectively ``username + password``)
  - LinkedIn (for surfaces their API can't reach): ``session_cookie``
    captured from a logged-in browser session
  - Browserbase / Playwright: persistent profile reference id
  - Any future SaaS that requires UI-driven login

This module declares those shapes as first-class data — what fields
they carry, which are required, what each one means — so that
``UnifiedCredentialService`` can validate on store, validate on
retrieve, and so other code can ask "what's the shape of this
credential" without inspecting the stored JSON.

Design constraints:

- **Purely additive.** The existing ``api:``, ``oauth:``, ``tool:``,
  ``mcp:``, ``system:`` key conventions are untouched. New
  shape-validated credentials use a new ``cred:`` key prefix and a new
  pair of methods on ``UnifiedCredentialService``.
- **Tenant-agnostic.** Nothing in this file mentions Substack, Bluesky,
  Uncertain Eric, or any specific tenant or platform. Shapes describe
  generic auth-credential patterns; tenants pick the shape that matches
  the platform they're integrating with.
- **No new encryption / cascade / RLS code.** Everything storage-side
  goes through the existing ``SecretsProvider`` path; we just put a
  thin validating wrapper above it.

Adding a new shape: append to ``SHAPES`` with a short description that
names the access pattern, list required fields, and (if any) optional
fields. Update the docs reference in ``docs/architecture/CREDENTIAL_ARCHITECTURE.md``.
Anything beyond that is a different concern (e.g. browser-session
expiry handling lives in the browser MCP, not here).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, Mapping, Tuple


class CredentialShapeError(ValueError):
    """Raised when a credential dict doesn't match its declared shape.

    Subclass of ``ValueError`` so call sites that already except
    ``ValueError`` on bad-input (most of them) catch this without
    needing to import the type.
    """


class CredentialShapeMismatchError(CredentialShapeError):
    """Raised when retrieved credential's stored shape disagrees with caller's expected shape."""


@dataclass(frozen=True)
class CredentialShape:
    """Declarative description of a credential's field structure.

    ``shape_type`` is the stable identifier persisted in the encrypted
    blob's metadata; never rename one of these without a migration plan.

    ``required_fields`` and ``optional_fields`` are validated at store
    time. ``field_types`` constrains values to a primitive Python type
    each (``str``, ``int``, ``bool``); we deliberately don't model
    nested structures here — if a shape needs richer typing, the right
    answer is usually a new shape, not a nested schema.
    """

    shape_type: str
    description: str
    required_fields: Tuple[str, ...] = ()
    optional_fields: Tuple[str, ...] = ()
    # Maps field name → expected primitive Python type. Fields not in
    # this map are accepted as Any (useful for free-form ``extra``
    # blobs).
    field_types: Mapping[str, type] = field(default_factory=dict)

    def all_field_names(self) -> Tuple[str, ...]:
        return tuple(self.required_fields) + tuple(self.optional_fields)

    def validate(self, values: Mapping[str, Any]) -> None:
        """Raise CredentialShapeError if ``values`` doesn't fit this shape.

        Rules (kept deliberately strict — credential bugs that surface
        on retrieval are very expensive to debug):

        - Every required field must be present and non-empty.
        - Every present field with a declared type must match it
          (``isinstance``-level check; ``bool`` is *not* accepted where
          ``int`` is declared because it's a subclass and that's almost
          always a programming bug here).
        - No unexpected fields beyond required + optional + the
          reserved ``__shape__`` / ``__metadata__`` keys. This keeps
          callers from silently storing data the retrieve path can't
          see.
        """
        if not isinstance(values, Mapping):
            raise CredentialShapeError(
                f"Credential shape '{self.shape_type}' expects a dict, got {type(values).__name__}"
            )

        # Required-field presence
        missing = [f for f in self.required_fields if not _present_and_truthy(values.get(f))]
        if missing:
            raise CredentialShapeError(
                f"Credential shape '{self.shape_type}' is missing required field(s): "
                f"{', '.join(sorted(missing))}"
            )

        # Type checks for present fields
        for field_name, value in values.items():
            if field_name in _RESERVED_FIELDS:
                continue
            expected = self.field_types.get(field_name)
            if expected is None:
                continue
            # bool is a subclass of int — reject it explicitly where the
            # caller declared int so a True/False slip doesn't become 1/0.
            if expected is int and isinstance(value, bool):
                raise CredentialShapeError(
                    f"Credential shape '{self.shape_type}' field '{field_name}' "
                    f"declared as int but got bool ({value!r})"
                )
            if not isinstance(value, expected):
                raise CredentialShapeError(
                    f"Credential shape '{self.shape_type}' field '{field_name}' "
                    f"expected {expected.__name__}, got {type(value).__name__}"
                )

        # Unexpected fields
        allowed = set(self.required_fields) | set(self.optional_fields) | _RESERVED_FIELDS
        extra = [k for k in values if k not in allowed]
        if extra:
            raise CredentialShapeError(
                f"Credential shape '{self.shape_type}' got unexpected field(s): "
                f"{', '.join(sorted(extra))}. Add to required_fields/optional_fields "
                f"if intentional, or remove from the call site."
            )


# Reserved keys that ``UnifiedCredentialService`` writes into the stored
# blob itself for round-trip integrity. Shape validators must ignore
# them so a stored-then-retrieved blob is identical-shape to the
# original input. Never collide with these in a shape definition.
_RESERVED_FIELDS = frozenset({"__shape__", "__stored_at__"})


def _present_and_truthy(value: Any) -> bool:
    """``None``, empty string, empty bytes, empty list/tuple/dict count as missing.

    Zero is allowed (0 is a legal value for some int fields). bool False
    is allowed (it's a legitimate field value for an explicit flag).
    """
    if value is None:
        return False
    if isinstance(value, (str, bytes)) and len(value) == 0:
        return False
    if isinstance(value, (list, tuple, dict, set)) and len(value) == 0:
        return False
    return True


# ---------------------------------------------------------------------------
# The registry. Order doesn't matter; identifiers do.
# ---------------------------------------------------------------------------

#: Symmetric API key (the original shape — kept here so the registry
#: is the *single* source of shape truth, even though existing
#: ``set_provider_api_key`` / ``get_provider_api_key`` predate it and
#: do not currently use the new validation path).
API_KEY = CredentialShape(
    shape_type="api_key",
    description=(
        "A single opaque secret string passed in an Authorization header "
        "or query parameter. The traditional 'paste your key here' shape."
    ),
    required_fields=("api_key",),
    optional_fields=("endpoint", "extra"),
    field_types={"api_key": str, "endpoint": str, "extra": dict},
)

#: OAuth 2.x access + refresh + metadata. Mirrors the existing
#: ``OAuthTokens`` dataclass so the new generic path can store/retrieve
#: the same shape if a caller wants the validated wrapper.
OAUTH_TOKEN = CredentialShape(
    shape_type="oauth_token",
    description=(
        "OAuth 2.x access token plus optional refresh token and "
        "provider-specific metadata. Includes expires_at when the "
        "issuer provides one."
    ),
    required_fields=("access_token",),
    optional_fields=("refresh_token", "token_type", "expires_at", "scope", "extra"),
    field_types={
        "access_token": str,
        "refresh_token": str,
        "token_type": str,
        # expires_at is stored as ISO-8601 string at this layer; the
        # caller parses/produces datetimes. Keeping it str-typed here
        # avoids dragging datetime serialization concerns into the
        # storage wrapper.
        "expires_at": str,
        "scope": str,
        "extra": dict,
    },
)

#: Username + password. The shape that unlocks every web platform that
#: doesn't have an API or whose API can't reach all surfaces.
#:
#: Notable: ``mfa_secret`` is optional and OTP-only. Anything more
#: elaborate (push-based 2FA, hardware keys) lives in human-in-the-loop
#: territory and uses ``contact_human`` from the human_interaction MCP
#: instead of a credential shape.
USERNAME_PASSWORD = CredentialShape(
    shape_type="username_password",
    description=(
        "Username + password for UI-driven login flows against web "
        "platforms that don't expose APIs (Substack, etc.) or whose APIs "
        "can't reach surfaces the UI can (Notes, drafts, custom embeds)."
    ),
    required_fields=("username", "password"),
    optional_fields=("login_url", "mfa_secret", "extra"),
    field_types={
        "username": str,
        "password": str,
        "login_url": str,
        # TOTP shared secret (base32) for sites that allow software 2FA.
        # Without this field, a 2FA-enabled login routes through
        # ``contact_human`` for OTP entry — by design.
        "mfa_secret": str,
        "extra": dict,
    },
)

#: A session-cookie credential captured from a logged-in browser. Used
#: when a platform's login flow is too elaborate for a username/password
#: replay (heavy bot detection, captcha gates, etc.) or when the
#: operator wants to log in once and let the agent reuse the session.
#:
#: We deliberately model ``cookie_jar`` as the canonical field rather
#: than a single string — most browsers store multiple cookies for one
#: site, and the import/export path (Playwright's storage_state.json,
#: Browserbase's session export) is multi-cookie.
SESSION_COOKIE = CredentialShape(
    shape_type="session_cookie",
    description=(
        "A captured browser session — typically cookies + localStorage "
        "snapshot — sufficient to resume an authenticated session "
        "without re-running the login flow. Replaces username/password "
        "when bot detection or 2FA makes replayed-login infeasible."
    ),
    required_fields=("domain", "cookie_jar"),
    optional_fields=("local_storage", "session_storage", "captured_at", "extra"),
    field_types={
        "domain": str,
        # cookie_jar is the Playwright/Puppeteer storage_state shape:
        # a list of dicts with name/value/domain/path/expires/etc.
        # Stored as-is so import/export round-trips cleanly.
        "cookie_jar": list,
        "local_storage": dict,
        "session_storage": dict,
        "captured_at": str,  # ISO-8601
        "extra": dict,
    },
)

#: Reference to a persistent browser profile managed by a backend
#: (Browserbase context id, Playwright user-data-dir path, etc.). The
#: profile itself lives in the backend; the credential just points at
#: it. This is the right shape when the platform you're publishing to
#: needs a "real-looking browser" (consistent user-agent, plugins, etc.)
#: rather than a fresh sandbox each run.
BROWSER_PROFILE_REF = CredentialShape(
    shape_type="browser_profile_ref",
    description=(
        "Pointer to a persistent browser profile in an external backend "
        "(Browserbase context id, Playwright user-data-dir, remote "
        "Chrome instance handle, etc.). The profile itself is managed "
        "by the backend; this credential just identifies it."
    ),
    required_fields=("backend", "profile_id"),
    optional_fields=("display_name", "expires_at", "extra"),
    field_types={
        "backend": str,
        "profile_id": str,
        "display_name": str,
        "expires_at": str,  # ISO-8601
        "extra": dict,
    },
)


#: The shape registry. Keep ``SHAPES.keys()`` matched to the
#: ``shape_type`` field of each value.
SHAPES: Dict[str, CredentialShape] = {
    shape.shape_type: shape
    for shape in (
        API_KEY,
        OAUTH_TOKEN,
        USERNAME_PASSWORD,
        SESSION_COOKIE,
        BROWSER_PROFILE_REF,
    )
}


def get_shape(shape_type: str) -> CredentialShape:
    """Look up a shape by type. Raises ``CredentialShapeError`` if unknown.

    Centralizing the lookup behind a function (rather than direct dict
    access) gives callers a single, well-typed error path when they
    pass a typo or a shape that was renamed.
    """
    shape = SHAPES.get(shape_type)
    if shape is None:
        raise CredentialShapeError(
            f"Unknown credential shape '{shape_type}'. "
            f"Known shapes: {', '.join(sorted(SHAPES))}"
        )
    return shape


def known_shape_types() -> Iterable[str]:
    """Return the registered shape names. Useful for admin UI dropdowns."""
    return tuple(SHAPES.keys())
