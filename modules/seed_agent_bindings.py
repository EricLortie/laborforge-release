"""Per-agent credential and inbox-binding seeder.

Reads ``config/agent_bindings.yaml`` (gitignored) and applies every
declared binding to the database. Operates in three steps per entry:

  1. Store the credential via ``UnifiedCredentialService.store_credential``
     using the P1 credential shape registry.
  2. Create or match the ``EmailProvider`` row in the target ecosystem.
  3. Bind the agent to the address via
     ``AgentInboxProvisioningService.provision_agent_inbox(external_address=...)``.

Companion file: ``config/api_keys.yaml`` (ecosystem-level provider
credentials — Anthropic, OpenAI, OpenRouter). These are intentionally
separate because their lifecycle and ownership differ — ecosystem
provider keys belong to the platform operator; per-agent bindings
belong to whoever is configuring that specific agent.

Schema documentation: ``config/agent_bindings.yaml.example``.
Runbook for the dominant Gmail use case:
``docs/architecture/AGENT_INBOX_GMAIL_BINDING.md``.

Design constraints:

- **Idempotent.** Re-running the same file is a no-op for unchanged
  bindings. Updated credentials are re-stored; the EmailProvider row
  is matched by ``display_name`` (within the ecosystem); the agent
  binding is matched by ``(agent_id, email_provider_id)``.
- **Additive.** Removing an entry from the file does NOT delete the
  binding. Use ``AgentInboxProvisioningService.deprovision_agent_inbox``
  explicitly for that — silent deprovisioning out from under a running
  agent would be a real-world wreckage source.
- **Slug-keyed.** Ecosystems and agents matched by slug, not by ID,
  so the same YAML works across reset cycles.
- **Non-destructive on failure.** A single bad entry (missing
  ecosystem, malformed credential) is logged and skipped; the rest
  of the file applies. Returns a structured ``SeedResult`` with
  per-entry outcomes.
- **Pluggable for tests.** A ``credential_service_factory`` /
  ``provisioning_service_factory`` injection point lets tests use
  fake services without monkey-patching imports.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import yaml
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Provider presets fill in the standard hosts/ports for common email
# services. Operators can override individual fields. Adding a preset:
# (1) extend this dict, (2) document in agent_bindings.yaml.example.
_PROVIDER_PRESETS: Dict[str, Dict[str, Any]] = {
    "gmail-imap": {
        "provider_name": "smtp",  # the platform's IMAP/SMTP provider class
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "use_ssl": True,
        "use_tls": True,
        "polling_interval": 60,
    },
    "outlook-imap": {
        "provider_name": "smtp",
        "imap_host": "outlook.office365.com",
        "imap_port": 993,
        "smtp_host": "smtp.office365.com",
        "smtp_port": 587,
        "use_ssl": True,
        "use_tls": True,
        "polling_interval": 60,
    },
    "fastmail-imap": {
        "provider_name": "smtp",
        "imap_host": "imap.fastmail.com",
        "imap_port": 993,
        "smtp_host": "smtp.fastmail.com",
        "smtp_port": 465,
        "use_ssl": True,
        "use_tls": True,
        "polling_interval": 60,
    },
}

# Schema version this seeder understands. Higher versions warn but
# continue (best-effort); lower versions also warn but apply.
_SUPPORTED_SCHEMA_VERSION = 1

_DEFAULT_CONFIG_PATH = Path("config/agent_bindings.yaml")


# Reserved keys the credential service tacks onto stored payloads. These
# are internal markers (shape type + storage timestamp), not user-data,
# so they must be stripped before comparing stored vs. about-to-store
# credentials for rotation detection.
_CREDENTIAL_RESERVED_FIELDS = frozenset({"__shape__", "__stored_at__"})


def _credential_values_match(
    existing: Optional[Dict[str, Any]],
    new: Optional[Dict[str, Any]],
) -> bool:
    """Return True iff the two credential dicts carry the same user fields.

    Reserved metadata (``__shape__``, ``__stored_at__``) is ignored —
    a re-seed always updates the timestamp, but the operator hasn't
    rotated anything unless the actual ``username`` / ``password`` /
    other user fields changed.

    ``None`` existing (no credential at this key yet) is treated as a
    mismatch — a fresh-store is a rotation from "nothing" to "something",
    which from a verification-status perspective is the same as a
    password rotation: the connection hasn't been verified yet.
    """
    if existing is None:
        return False

    def _strip(d: Dict[str, Any]) -> Dict[str, Any]:
        return {k: v for k, v in d.items() if k not in _CREDENTIAL_RESERVED_FIELDS}

    return _strip(existing) == _strip(new or {})


def _safely_get_credential(
    cred_service: Any,
    *,
    namespace: str,
    identifier: str,
    expected_shape: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Wrapper around ``UnifiedCredentialService.get_credential`` that
    treats missing methods and ``CredentialShapeMismatchError`` as
    "credential not present" for rotation-detection purposes.

    Why this exists:

      - Test fakes don't always implement ``get_credential``; treating
        their absence as "not present" lets the rotation path test in
        isolation without forcing every fake to grow this method.
      - A shape-mismatch (e.g. operator stored ``api_key`` last cycle,
        is storing ``username_password`` this cycle) IS a rotation —
        the new credential will replace the old. Treating it as "not
        present" makes the seeder mark the EmailProvider unverified
        on a shape-change.
    """
    getter = getattr(cred_service, "get_credential", None)
    if getter is None:
        return None
    try:
        return getter(
            namespace=namespace,
            identifier=identifier,
            expected_shape=expected_shape,
        )
    except Exception:
        # Either CredentialShapeMismatchError or decryption / cascade
        # failure — both mean "we don't have a usable existing credential"
        # so rotation detection should treat this as a fresh-store.
        return None


def _oauth_status_for_credential_shape(
    credential_shape: Optional[str],
) -> str:
    """Map a P1 credential shape to the right ``oauth_status`` for the
    EmailProvider row.

    Mapping:

      - ``oauth_token``     -> ``"needs_auth"`` (operator must complete
                              the OAuth flow). The existing OAuth
                              notification service will fire.
      - ``username_password``, ``api_key``, ``session_cookie``,
        ``browser_profile_ref``, anything else, or None
                            -> ``"not_required"``. Non-OAuth path; the
                              OAuth notification service correctly
                              no-ops. Verification notification (P2 of
                              this work) handles the IMAP-test gate
                              for these.
    """
    if (credential_shape or "").strip() == "oauth_token":
        return "needs_auth"
    return "not_required"


# ---------------------------------------------------------------------------
# Result dataclasses — what the seeder returns
# ---------------------------------------------------------------------------

@dataclass
class BindingResult:
    """Outcome of seeding one (ecosystem, agent, email_binding) triple."""

    ecosystem_slug: str
    agent_slug: str
    external_address: Optional[str]
    status: str  # "applied" | "updated" | "skipped" | "error"
    detail: Optional[str] = None
    # Distinct from ``status`` so the caller can tell "fresh creation"
    # apart from "idempotent re-run" in audit logs.
    credential_stored: bool = False
    provider_created: bool = False
    binding_created: bool = False


@dataclass
class SeedResult:
    """Aggregate outcome of seeding the whole file."""

    config_path: str
    schema_version: int
    total_entries: int = 0
    applied: int = 0
    skipped: int = 0
    errors: int = 0
    per_binding: List[BindingResult] = field(default_factory=list)
    # Top-level error if the file itself failed to load. None on success.
    load_error: Optional[str] = None

    @property
    def success(self) -> bool:
        """True iff the file loaded and no entries errored."""
        return self.load_error is None and self.errors == 0


# ---------------------------------------------------------------------------
# Public entrypoint
# ---------------------------------------------------------------------------

def seed_agent_bindings_from_config(
    config_path: Optional[Path] = None,
    *,
    db: Optional[Session] = None,
    dry_run: bool = False,
) -> SeedResult:
    """Read the agent-bindings YAML and apply every declared binding.

    Args:
        config_path: Path to the YAML. Defaults to
            ``config/agent_bindings.yaml``. The file is gitignored;
            missing-file is not an error (returns an empty SeedResult
            with the file path noted).
        db: Existing SQLAlchemy session. If None, opens its own via
            ``SessionLocal()`` and closes when done.
        dry_run: When True, parse + validate the file but skip all
            mutations. Useful for ``lf seed --dry-run`` style sanity
            checks. The returned ``per_binding`` still describes what
            *would* have happened, with status="applied" (or "skipped"
            / "error") matching the real-run outcome.

    Returns:
        ``SeedResult`` with per-entry outcomes. Never raises on
        recoverable per-entry errors — those land in ``per_binding``
        with status="error". Only file-loading errors fail the whole
        run.
    """
    from modules.database import SessionLocal

    cfg_path = Path(config_path) if config_path else _DEFAULT_CONFIG_PATH

    own_session = db is None
    if db is None:
        db = SessionLocal()

    try:
        seeder = AgentBindingSeeder(db=db, dry_run=dry_run)
        return seeder.run(cfg_path)
    finally:
        if own_session:
            db.close()


# ---------------------------------------------------------------------------
# The seeder
# ---------------------------------------------------------------------------

class AgentBindingSeeder:
    """Stateful seeder. Single instance handles one config-file pass.

    Pluggable internals:

    - ``credential_service_factory(db, ecosystem_id)`` — returns
      a credential-service-shaped object with ``store_credential``.
      Defaults to ``UnifiedCredentialService``.
    - ``provisioning_service_factory(db, ecosystem_id)`` — returns
      a provisioning-service-shaped object with ``provision_agent_inbox``.
      Defaults to ``AgentInboxProvisioningService``.

    Tests inject fakes; production passes None and the defaults kick in.
    """

    def __init__(
        self,
        db: Session,
        *,
        dry_run: bool = False,
        credential_service_factory: Optional[Callable[..., Any]] = None,
        provisioning_service_factory: Optional[Callable[..., Any]] = None,
    ):
        self.db = db
        self.dry_run = dry_run
        self._cred_factory = credential_service_factory
        self._prov_factory = provisioning_service_factory

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------
    def run(self, config_path: Path) -> SeedResult:
        result = SeedResult(
            config_path=str(config_path),
            schema_version=0,
        )

        # File missing: not an error; the file is optional.
        if not config_path.exists():
            logger.info(
                "Agent bindings config not found at %s — skipping seeding "
                "(this file is gitignored; copy %s.example to enable).",
                config_path, config_path,
            )
            return result

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f)
        except (yaml.YAMLError, OSError) as e:
            result.load_error = f"Failed to parse {config_path}: {e}"
            logger.error(result.load_error)
            return result

        if raw is None:
            # Empty file is valid (no bindings declared).
            return result

        if not isinstance(raw, dict):
            result.load_error = (
                f"Expected a YAML mapping at the root of {config_path}, "
                f"got {type(raw).__name__}."
            )
            logger.error(result.load_error)
            return result

        # Schema-version handling: warn on drift but continue.
        version = raw.get("version")
        try:
            result.schema_version = int(version) if version is not None else 0
        except (TypeError, ValueError):
            result.schema_version = 0
        if result.schema_version != _SUPPORTED_SCHEMA_VERSION:
            logger.warning(
                "agent_bindings.yaml schema version is %r; seeder supports "
                "version %d. Continuing with best-effort parsing.",
                version, _SUPPORTED_SCHEMA_VERSION,
            )

        ecosystems_block = raw.get("ecosystems") or {}
        if not isinstance(ecosystems_block, dict):
            result.load_error = (
                f"`ecosystems` must be a mapping; got {type(ecosystems_block).__name__}."
            )
            logger.error(result.load_error)
            return result

        # Iterate. Each entry is bounded by its own try/except so one
        # bad binding doesn't break the rest of the file.
        for ecosystem_slug, ecosystem_block in ecosystems_block.items():
            self._process_ecosystem(
                ecosystem_slug=str(ecosystem_slug),
                ecosystem_block=ecosystem_block or {},
                result=result,
            )

        logger.info(
            "Agent-bindings seeder finished: total=%d applied=%d skipped=%d errors=%d",
            result.total_entries, result.applied, result.skipped, result.errors,
        )
        return result

    # ------------------------------------------------------------------
    # Per-ecosystem
    # ------------------------------------------------------------------
    def _process_ecosystem(
        self,
        *,
        ecosystem_slug: str,
        ecosystem_block: Dict[str, Any],
        result: SeedResult,
    ) -> None:
        from modules.models import Ecosystem

        ecosystem = (
            self.db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        )
        if ecosystem is None:
            logger.warning(
                "agent_bindings: ecosystem slug %r not found; skipping its bindings.",
                ecosystem_slug,
            )
            # Count each declared binding in this ecosystem as skipped
            # so the aggregate "what happened" numbers are honest.
            agents_block = ecosystem_block.get("agents") or {}
            for agent_slug, agent_block in agents_block.items():
                for binding in (agent_block or {}).get("email_bindings") or []:
                    result.total_entries += 1
                    result.skipped += 1
                    result.per_binding.append(BindingResult(
                        ecosystem_slug=ecosystem_slug,
                        agent_slug=str(agent_slug),
                        external_address=(binding or {}).get("external_address"),
                        status="skipped",
                        detail="ecosystem not found",
                    ))
            return

        agents_block = ecosystem_block.get("agents") or {}
        if not isinstance(agents_block, dict):
            logger.warning(
                "agent_bindings: %s.agents must be a mapping; got %s. Skipping.",
                ecosystem_slug, type(agents_block).__name__,
            )
            return

        for agent_slug, agent_block in agents_block.items():
            self._process_agent(
                ecosystem=ecosystem,
                agent_slug=str(agent_slug),
                agent_block=agent_block or {},
                result=result,
            )

    # ------------------------------------------------------------------
    # Per-agent
    # ------------------------------------------------------------------
    def _process_agent(
        self,
        *,
        ecosystem: Any,
        agent_slug: str,
        agent_block: Dict[str, Any],
        result: SeedResult,
    ) -> None:
        from modules.models import Agent

        agent = (
            self.db.query(Agent)
            .filter(Agent.slug == agent_slug, Agent.ecosystem_id == ecosystem.id)
            .first()
        )
        agent_missing = agent is None
        if agent_missing:
            logger.warning(
                "agent_bindings: agent slug %r not found in ecosystem %r; "
                "skipping its bindings.",
                agent_slug, ecosystem.slug,
            )

        email_bindings = agent_block.get("email_bindings") or []
        if not isinstance(email_bindings, list):
            logger.warning(
                "agent_bindings: %s.%s.email_bindings must be a list; got %s. Skipping.",
                ecosystem.slug, agent_slug, type(email_bindings).__name__,
            )
            return

        for binding_spec in email_bindings:
            result.total_entries += 1
            if not isinstance(binding_spec, dict):
                result.errors += 1
                result.per_binding.append(BindingResult(
                    ecosystem_slug=ecosystem.slug,
                    agent_slug=agent_slug,
                    external_address=None,
                    status="error",
                    detail="email binding entry must be a mapping",
                ))
                continue

            if agent_missing:
                result.skipped += 1
                result.per_binding.append(BindingResult(
                    ecosystem_slug=ecosystem.slug,
                    agent_slug=agent_slug,
                    external_address=binding_spec.get("external_address"),
                    status="skipped",
                    detail="agent not found",
                ))
                continue

            try:
                outcome = self._apply_email_binding(
                    ecosystem=ecosystem,
                    agent=agent,
                    binding_spec=binding_spec,
                )
            except Exception as e:  # noqa: BLE001 — per-entry boundary
                logger.exception(
                    "agent_bindings: error applying %s.%s binding %r",
                    ecosystem.slug, agent_slug,
                    binding_spec.get("external_address"),
                )
                result.errors += 1
                result.per_binding.append(BindingResult(
                    ecosystem_slug=ecosystem.slug,
                    agent_slug=agent_slug,
                    external_address=binding_spec.get("external_address"),
                    status="error",
                    detail=str(e),
                ))
                continue

            result.per_binding.append(outcome)
            if outcome.status == "error":
                result.errors += 1
            elif outcome.status == "skipped":
                result.skipped += 1
            else:
                result.applied += 1

    # ------------------------------------------------------------------
    # Per-binding (the heart of the seeder)
    # ------------------------------------------------------------------
    def _apply_email_binding(
        self,
        *,
        ecosystem: Any,
        agent: Any,
        binding_spec: Dict[str, Any],
    ) -> BindingResult:
        from modules.services.agent_inbox_provisioning_service import (
            AgentInboxProvisioningService,
        )
        from modules.services.credential_service import UnifiedCredentialService

        external_address = (binding_spec.get("external_address") or "").strip()
        if not external_address:
            return BindingResult(
                ecosystem_slug=ecosystem.slug,
                agent_slug=agent.slug,
                external_address=None,
                status="error",
                detail="external_address is required",
            )

        # ── Step 1: store the credential via P1 ─────────────────────
        cred_spec = binding_spec.get("credential") or {}
        if not isinstance(cred_spec, dict) or not cred_spec.get("shape"):
            return BindingResult(
                ecosystem_slug=ecosystem.slug,
                agent_slug=agent.slug,
                external_address=external_address,
                status="error",
                detail="credential block missing or shape unspecified",
            )

        namespace = (cred_spec.get("namespace") or "").strip() or "agent_external"
        identifier = (
            (cred_spec.get("identifier") or "").strip() or agent.slug
        )
        shape_type = cred_spec["shape"].strip()
        values = cred_spec.get("values") or {}
        if not isinstance(values, dict):
            return BindingResult(
                ecosystem_slug=ecosystem.slug,
                agent_slug=agent.slug,
                external_address=external_address,
                status="error",
                detail="credential.values must be a mapping",
            )

        credential_stored = False
        credential_changed = True  # Conservative default: dry-run treats every
                                   # binding as changed so test plans see what
                                   # *would* fire.
        if not self.dry_run:
            cred_service = (
                self._cred_factory(self.db, ecosystem.id)
                if self._cred_factory is not None
                else UnifiedCredentialService(self.db, ecosystem_id=ecosystem.id)
            )
            # Rotation detection: if the credential at this key already
            # holds the same values we're about to write, this is an
            # idempotent no-op re-seed. If it holds different values, the
            # operator just rotated the password and the EmailProvider
            # row's verification_status needs to flip back to "unverified"
            # so the operator's "Verify Connection" action runs against
            # the new creds before the agent uses them.
            existing_credential = _safely_get_credential(
                cred_service,
                namespace=namespace,
                identifier=identifier,
                expected_shape=shape_type,
            )
            credential_changed = not _credential_values_match(
                existing_credential, values
            )
            cred_service.store_credential(
                namespace=namespace,
                identifier=identifier,
                shape_type=shape_type,
                values=values,
            )
            credential_stored = True

        # ── Step 2: create or match the EmailProvider ───────────────
        provider_spec = binding_spec.get("provider") or {}
        if not isinstance(provider_spec, dict):
            return BindingResult(
                ecosystem_slug=ecosystem.slug,
                agent_slug=agent.slug,
                external_address=external_address,
                status="error",
                detail="provider block must be a mapping",
                credential_stored=credential_stored,
            )

        # Thread the credential shape through to the provider resolver
        # so it can set ``oauth_status`` correctly (OAuth shapes get
        # ``"needs_auth"``; everything else gets ``"not_required"``).
        # Stashed under a double-underscore key the operator wouldn't
        # accidentally collide with.
        provider_spec_with_shape = dict(provider_spec)
        provider_spec_with_shape["__credential_shape"] = shape_type

        # Build the secrets_ref pointer once — both provider_config
        # (outbound SMTP) and inbound_config (inbound IMAP) embed it
        # instead of plaintext password. The credential itself stays
        # in UnifiedCredentialService (encrypted at rest); the JSONB
        # columns hold only the pointer + non-sensitive connection
        # settings.
        secrets_ref = {
            "namespace": namespace,
            "identifier": identifier,
            "shape": shape_type,
        }

        provider, provider_created = self._resolve_or_create_provider(
            ecosystem=ecosystem,
            provider_spec=provider_spec_with_shape,
            credential_values=values,
            secrets_ref=secrets_ref,
            credential_changed=credential_changed,
        )
        if provider is None:
            return BindingResult(
                ecosystem_slug=ecosystem.slug,
                agent_slug=agent.slug,
                external_address=external_address,
                status="error",
                detail="provider could not be resolved or created",
                credential_stored=credential_stored,
            )

        # ── Step 3: bind the agent ───────────────────────────────────
        binding_created = False
        if not self.dry_run:
            prov_service = (
                self._prov_factory(self.db, ecosystem.id)
                if self._prov_factory is not None
                else AgentInboxProvisioningService(self.db, ecosystem_id=ecosystem.id)
            )
            info = prov_service.provision_agent_inbox(
                agent_id=agent.id,
                external_address=external_address,
                email_provider_id=provider.id,
            )
            binding_created = bool(info.newly_provisioned)

        # ── Step 4: surface "action required" notifications ────────
        # Two notification flows fire together; they're mutually
        # exclusive in practice (the verification flow's first action
        # is to skip when the OAuth flow has work to do), so calling
        # both is safe and the right surface fires for the provider's
        # actual state:
        #
        #   - sync_provider_oauth_notifications: fires the
        #     "Authorization Required" notification for OAuth-backed
        #     providers (oauth_status in needs_auth/expired/error);
        #     no-ops for non-OAuth providers.
        #   - sync_provider_verification_notifications: fires the
        #     "Verify Connection" notification for non-OAuth providers
        #     in verification_status unverified/failed; no-ops when
        #     OAuth-blocked (the OAuth notification handles that) or
        #     when already verified.
        #
        # Both calls are non-fatal — notification failures don't abort
        # the binding.
        if not self.dry_run:
            self._sync_oauth_notifications(provider)
            self._sync_verification_notifications(provider)

        # ── Commit the binding so the EmailProvider row's JSONB
        # ── changes land. Previously the seeder relied on downstream
        # ── services (provisioning, notification) to commit, which
        # ── worked on first-create but silently rolled back the
        # ── secrets_ref migration on idempotent re-runs where no new
        # ── rows were created. Per-binding commit makes each binding
        # ── atomic: either fully applied or not at all.
        if not self.dry_run:
            try:
                self.db.commit()
            except Exception as commit_exc:  # noqa: BLE001
                # Commit failed — credential service already committed
                # its write independently (orphaned), but we can roll
                # back the EmailProvider / binding changes and surface
                # the error.
                self.db.rollback()
                return BindingResult(
                    ecosystem_slug=ecosystem.slug,
                    agent_slug=agent.slug,
                    external_address=external_address,
                    status="error",
                    detail=f"commit failed: {commit_exc}",
                    credential_stored=credential_stored,
                    provider_created=False,
                    binding_created=False,
                )

        return BindingResult(
            ecosystem_slug=ecosystem.slug,
            agent_slug=agent.slug,
            external_address=external_address,
            status="applied",
            credential_stored=credential_stored,
            provider_created=provider_created,
            binding_created=binding_created,
        )

    def _sync_oauth_notifications(self, provider: Any) -> None:
        """Wrapper around ``AgentOAuthNotificationService.sync_provider_oauth_notifications``.

        Pulled out for testability and to keep the per-binding step
        block readable. Failures are caught + logged at WARNING so a
        broken notification path can't prevent a real binding from
        committing — the binding's value is the agent → mailbox wire,
        not the operator-side action notification.
        """
        try:
            from modules.services.agent_oauth_notification_service import (
                AgentOAuthNotificationService,
            )
            AgentOAuthNotificationService(
                self.db, provider.ecosystem_id,
            ).sync_provider_oauth_notifications(
                provider_type="email",
                provider=provider,
            )
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "Failed to sync OAuth notifications for provider %s: %s",
                getattr(provider, "id", "?"), e,
            )

    def _sync_verification_notifications(self, provider: Any) -> None:
        """Wrapper around ``AgentOAuthNotificationService.sync_provider_verification_notifications``.

        Fires the "Verify Connection" notification for non-OAuth
        providers that haven't been verified yet (or that failed
        verification). The notification's action button kicks off
        ``ProviderVerificationService.verify_email_provider`` via
        ``POST /api/email-providers/{id}/verify``.

        Same failure semantics as the OAuth path: non-fatal,
        WARNING-logged.
        """
        try:
            from modules.services.agent_oauth_notification_service import (
                AgentOAuthNotificationService,
            )
            AgentOAuthNotificationService(
                self.db, provider.ecosystem_id,
            ).sync_provider_verification_notifications(
                provider_type="email",
                provider=provider,
            )
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "Failed to sync verification notifications for provider %s: %s",
                getattr(provider, "id", "?"), e,
            )

    # ------------------------------------------------------------------
    # Provider create / match
    # ------------------------------------------------------------------
    def _resolve_or_create_provider(
        self,
        *,
        ecosystem: Any,
        provider_spec: Dict[str, Any],
        credential_values: Dict[str, Any],
        secrets_ref: Optional[Dict[str, Any]] = None,
        credential_changed: bool = True,
    ) -> tuple[Optional[Any], bool]:
        """Find or create the EmailProvider row for this binding.

        Matching key: ``(ecosystem_id, display_name)``. Operators are
        expected to keep ``display_name`` stable across reset cycles;
        if they rename, the seeder creates a new row rather than
        clobbering an unrelated one.

        Returns ``(provider, created)`` where ``created`` indicates a
        fresh row vs an updated existing one.
        """
        from modules.models import EmailProvider

        # Resolve preset → flat dict of provider fields.
        merged_spec = self._merge_preset(provider_spec)

        display_name = (merged_spec.get("display_name") or "").strip()
        if not display_name:
            logger.warning(
                "agent_bindings: provider block missing display_name; cannot "
                "key the EmailProvider row idempotently."
            )
            return None, False

        existing = (
            self.db.query(EmailProvider)
            .filter(
                EmailProvider.ecosystem_id == ecosystem.id,
                EmailProvider.display_name == display_name,
            )
            .first()
        )

        provider_config, inbound_config = self._build_provider_configs(
            merged_spec=merged_spec,
            credential_values=credential_values,
            secrets_ref=secrets_ref,
        )

        # Compute the right oauth_status given the credential shape.
        # ``EmailProvider.oauth_status`` defaults to ``"needs_auth"`` on
        # the column, which is correct for OAuth-backed providers
        # (Gmail API, Microsoft Graph) but WRONG for IMAP / SMTP /
        # app-password setups — those don't have an OAuth flow at all
        # and shouldn't surface the "Authorization Required" notification.
        # We set ``oauth_status="not_required"`` for non-OAuth shapes so
        # the existing OAuth notification service correctly no-ops on
        # them (and the verification notification flow we're about to
        # add handles the IMAP-test-required signal instead).
        oauth_status = _oauth_status_for_credential_shape(
            credential_shape=self._credential_shape_for_provider(provider_spec)
        )

        if existing is not None:
            if self.dry_run:
                return existing, False
            existing.provider_name = merged_spec.get("provider_name") or existing.provider_name
            existing.provider_config = provider_config
            existing.inbound_config = inbound_config
            existing.is_active = bool(merged_spec.get("is_active", True))
            existing.is_default = bool(merged_spec.get("is_default", False))
            existing.supports_inbound = bool(merged_spec.get("supports_inbound", True))
            # Update oauth_status only if the new shape implies a
            # transition (e.g. an operator switched from OAuth to
            # app-password) — never clobber ``"authenticated"`` because
            # the operator may have completed OAuth between seeds.
            if existing.oauth_status not in ("authenticated", "connected"):
                existing.oauth_status = oauth_status
            # Rotation: if the credential value differs from what was
            # previously stored, the EmailProvider's verified state is
            # now stale — the new password may not actually work. Reset
            # to ``"unverified"`` so the verification-notification
            # surface re-fires and the operator runs the connection
            # test against the new creds. Verified-state preservation
            # (the test in TestVerificationStatusOnProviderCreate) still
            # holds when the credential hasn't changed.
            if credential_changed and getattr(existing, "verification_status", None) == "verified":
                existing.verification_status = "unverified"
                existing.verification_error = None
                # Clearing the last_checked_at is deliberate: the row
                # is now in "test against new creds pending" state, not
                # "we last checked at <when>". Operator sees a fresh
                # verification card.
                existing.verification_last_checked_at = None
            self.db.flush()
            return existing, False

        if self.dry_run:
            return _DryRunProvider(
                id=-1,
                ecosystem_id=ecosystem.id,
                display_name=display_name,
            ), True

        provider = EmailProvider(
            ecosystem_id=ecosystem.id,
            provider_name=merged_spec.get("provider_name") or "smtp",
            display_name=display_name,
            provider_config=provider_config,
            inbound_config=inbound_config,
            is_active=bool(merged_spec.get("is_active", True)),
            is_default=bool(merged_spec.get("is_default", False)),
            supports_inbound=bool(merged_spec.get("supports_inbound", True)),
            oauth_status=oauth_status,
            # Freshly-seeded providers always start at "unverified" so
            # the verification-notification surface (P2 of this work)
            # immediately surfaces them as "needs an operator to run
            # the connection test." Existing rows preserve whatever
            # state they had; only fresh creates seed this field.
            verification_status="unverified",
        )
        self.db.add(provider)
        self.db.flush()
        return provider, True

    @staticmethod
    def _credential_shape_for_provider(provider_spec: Dict[str, Any]) -> Optional[str]:
        """Look up the credential shape for the binding spec this
        provider belongs to.

        The seeder passes the binding's ``credential.shape`` field
        forward to this point so the provider creation can branch on
        it. Falls back to None when unavailable, in which case the
        caller defaults to ``oauth_status="not_required"`` (safe for
        the IMAP/app-password majority case).
        """
        # Callers stash the shape on the spec dict before invoking the
        # resolver. Keeps the resolver's signature stable.
        return provider_spec.get("__credential_shape")

    @staticmethod
    def _merge_preset(provider_spec: Dict[str, Any]) -> Dict[str, Any]:
        """Apply ``preset`` if specified, then overlay explicit fields.

        Result: a flat dict containing both the preset defaults AND
        the operator's explicit overrides, with the overrides winning.
        """
        merged: Dict[str, Any] = {}
        preset_name = provider_spec.get("preset")
        if preset_name:
            preset = _PROVIDER_PRESETS.get(str(preset_name))
            if preset is None:
                logger.warning(
                    "agent_bindings: unknown provider preset %r; ignoring.",
                    preset_name,
                )
            else:
                merged.update(preset)
        for key, value in provider_spec.items():
            if key == "preset":
                continue
            merged[key] = value
        return merged

    @staticmethod
    def _build_provider_configs(
        *,
        merged_spec: Dict[str, Any],
        credential_values: Dict[str, Any],
        secrets_ref: Optional[Dict[str, Any]] = None,
    ) -> tuple[Dict[str, Any], Dict[str, Any]]:
        """Project the merged provider spec into the two JSONB columns
        the EmailProvider row carries.

        The username is stored in plaintext in ``provider_config`` /
        ``inbound_config`` — usernames are non-sensitive connection
        metadata (often the same email address that's already in
        ``AgentEmailBinding.email_address``).

        The **password is never stored in JSONB**. Instead, a
        ``secrets_ref`` pointer is embedded in both columns. The actual
        credential lives in ``UnifiedCredentialService`` (encrypted at
        rest via the existing ``SecretsProvider`` path). At runtime,
        ``modules/services/email_provider_runtime.hydrate_secrets_ref``
        resolves the pointer to the plaintext ``imap_password`` /
        ``smtp_password`` fields the legacy provider classes still
        read.

        If ``secrets_ref`` is None (a non-credential-shaped binding —
        no caller uses this path today, but keeping the door open),
        falls back to writing the password inline for backward-compat.
        That path is deprecated and only kept so direct callers of
        this helper don't break.
        """
        username = credential_values.get("username")
        password = credential_values.get("password")

        provider_config: Dict[str, Any] = {
            "smtp_host": merged_spec.get("smtp_host"),
            "smtp_port": merged_spec.get("smtp_port"),
            "smtp_username": username,
            "use_tls": bool(merged_spec.get("use_tls", True)),
            "from_address": merged_spec.get("from_address") or username,
        }
        inbound_config: Dict[str, Any] = {
            "method": "imap",
            "imap_host": merged_spec.get("imap_host"),
            "imap_port": merged_spec.get("imap_port", 993),
            "imap_username": username,
            "use_ssl": bool(merged_spec.get("use_ssl", True)),
            "polling_interval": int(merged_spec.get("polling_interval", 60)),
        }

        if secrets_ref is not None:
            # Embed the pointer in both columns. The runtime layer
            # resolves it back to imap_password / smtp_password.
            provider_config["secrets_ref"] = dict(secrets_ref)
            inbound_config["secrets_ref"] = dict(secrets_ref)
        elif password is not None:
            # Legacy fallback for callers that don't pass a secrets_ref.
            # Production path always passes one; this branch exists so
            # tests and direct callers of the static method don't have
            # to construct a secrets_ref to exercise the projection.
            provider_config["smtp_password"] = password
            inbound_config["imap_password"] = password

        # Strip None entries so the stored JSON is clean.
        provider_config = {k: v for k, v in provider_config.items() if v is not None}
        inbound_config = {k: v for k, v in inbound_config.items() if v is not None}
        return provider_config, inbound_config


@dataclass
class _DryRunProvider:
    """Placeholder EmailProvider-shaped object for dry-run mode.

    The seeder needs to return *something* the per-binding step can
    treat as a provider when no DB writes happen. This carries enough
    surface for the call sites that touch ``.id``, ``.ecosystem_id``,
    ``.display_name``.
    """

    id: int
    ecosystem_id: int
    display_name: str
