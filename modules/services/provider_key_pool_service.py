"""Donated provider-key pool — deterministic, LLM-free failover (Phase 1 engine).

See docs/architecture/DONATED_KEY_POOL.md.

**Scoped:** every method is parameterized by ``ecosystem_id`` — the platform is
ecosystem 1; a tenant uses its own id. A tenant's pool serves only that tenant.

**LLM-free:** selection + rotation are pure DB; the key itself is resolved from
``UnifiedCredentialService`` (encrypted at rest). No inference is ever called,
so this works *during* an LLM outage.

**Gated + pass-through:** ``active_key()`` returns ``None`` when the ecosystem's
toggle is off or the pool has no healthy key — callers then use the normal
primary key, so the feature is completely inert until an operator opts in and a
key is donated.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, List, Optional

from sqlalchemy.orm import Session

from modules.models import Ecosystem, ProviderKeyPool, ProviderKeyRotationEvent

logger = logging.getLogger(__name__)

# A key is eligible for selection while active or untested (untested keys are
# tried optimistically; a failed attempt demotes them). Unavailable statuses:
# exhausted | auth_failed | revoked.
SELECTABLE_STATUSES = ("active", "untested")
CREDENTIAL_NAMESPACE = "donated_llm_keys"

# Providers that support donated-key failover today (each needs a health probe).
FAILOVER_PROVIDERS = frozenset({"openrouter"})
# Don't re-probe a key validated within this window — bounds probe volume during
# a sustained primary outage (every resolution would otherwise hit /credits).
HEALTH_FRESHNESS_S = 300

# Cascading-config default for the per-ecosystem donated-keys toggle. Default
# ENABLED: the platform accepts + uses donated keys everywhere unless an operator
# opts an ecosystem (or the whole platform, via the admin ecosystem) out. The
# pool is still inert until a key is actually donated, so default-on is safe.
DONATED_KEYS_ENABLED_DEFAULT = True


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _probe_openrouter_key(api_key: str, timeout: float = 8.0):
    """Validate an OpenRouter key → (ok, balance_usd). Never raises. No LLM.

    Reads the KEY's OWN remaining limit (GET /auth/key → ``limit_remaining``),
    NOT the account total — a donated key is frequently capped well below the
    donor's account balance, and the pool must rank/report what THIS key can
    actually spend. Only when the key is uncapped (``limit`` is null) does it
    fall back to the account ``/credits`` balance.
    """
    import requests

    hdr = {"Authorization": f"Bearer {api_key}"}
    try:
        k = requests.get("https://openrouter.ai/api/v1/auth/key", headers=hdr, timeout=timeout)
        if k.status_code != 200:
            return False, None
        data = (k.json() or {}).get("data") or {}
        limit = data.get("limit")
        if isinstance(limit, (int, float)):
            rem = data.get("limit_remaining")
            if isinstance(rem, (int, float)):
                return True, float(rem)
            usage = data.get("usage")
            if isinstance(usage, (int, float)):
                return True, max(0.0, float(limit) - float(usage))
            return True, float(limit)
        # Uncapped key — its ceiling is the account balance.
        c = requests.get("https://openrouter.ai/api/v1/credits", headers=hdr, timeout=timeout)
        if c.status_code == 200:
            cd = (c.json() or {}).get("data") or {}
            total, usage = cd.get("total_credits"), cd.get("total_usage")
            if isinstance(total, (int, float)) and isinstance(usage, (int, float)):
                return True, float(total) - float(usage)
        return True, None
    except Exception:
        return False, None


def _balance_exhausted(balance: Optional[float]) -> bool:
    """True when a probed balance/limit_remaining is at or below zero.

    Such a key is VALID (200 on ``/auth/key``) but UNUSABLE (402 on the next
    completion). It must be treated as exhausted, not healthy — otherwise it keeps
    ``status='active'`` → ``has_pool_failover`` stays True → the degradation
    monitor floors the provider score and the out-of-money outage never surfaces
    on any status surface (the "everything shows operational while broke" bug).
    ``None`` balance (uncapped/unknown) is NOT treated as exhausted.
    """
    return balance is not None and balance <= 0


@dataclass
class ResolvedPoolKey:
    """A pool key whose secret has been resolved, ready to hand to a call."""
    pool_id: int
    secret_identifier: str
    api_key: str
    provider: str
    balance_usd: Optional[float]


class ProviderKeyPoolService:
    """Scoped donated-key pool: select / rotate / record, all without an LLM."""

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        *,
        credential_service_factory: Optional[Callable[..., Any]] = None,
    ):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)
        # Injection point for tests (a fake credential service); production
        # passes None and the real UnifiedCredentialService is used.
        self._cred_factory = credential_service_factory

    # ------------------------------------------------------------------
    # Toggle (per-ecosystem)
    # ------------------------------------------------------------------
    def is_enabled(self) -> bool:
        """Whether donated-key fallback is enabled for this ecosystem.

        Resolved through cascading config: this ecosystem's
        ``settings.donated_keys.enabled`` → the admin ecosystem (platform)
        default → the hardcoded ``DONATED_KEYS_ENABLED_DEFAULT`` (enabled). So
        the feature is on by default everywhere and an operator opts an
        ecosystem — or the whole platform, via the admin ecosystem — OUT, the
        same way every other cascading tenant knob works. When off, the pool is
        never consulted (intake AND consumption) — the pass-through guarantee.
        """
        from modules.cascading_config import CascadingConfigManager

        value = CascadingConfigManager(self.db).get_setting(
            self.ecosystem_id, "donated_keys.enabled", DONATED_KEYS_ENABLED_DEFAULT
        )
        return bool(value)

    def _own_donated_keys(self) -> dict:
        """This ecosystem's OWN ``donated_keys`` settings block (NOT cascaded) —
        used to tell whether the resolved value is an explicit override or
        inherited."""
        eco = self.db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()
        settings = (getattr(eco, "settings", None) or {}) if eco else {}
        block = settings.get("donated_keys")
        return block if isinstance(block, dict) else {}

    def get_config(self) -> dict:
        """Resolved donated-keys config for the settings panel: the effective
        ``enabled`` value, whether it's ``inherited`` (no own override), and the
        platform ``default_enabled`` (so the UI can show what inheriting means)."""
        own = self._own_donated_keys()
        return {
            "enabled": self.is_enabled(),
            "inherited": "enabled" not in own,
            "default_enabled": DONATED_KEYS_ENABLED_DEFAULT,
        }

    # ------------------------------------------------------------------
    # Selection — the deterministic core
    # ------------------------------------------------------------------
    def _inherits_platform_pool(self) -> bool:
        """Whether this ecosystem draws on the platform (admin) donated pool.

        This is the SAME cascade rule the rest of the credential system uses:
        ``UnifiedCredentialService`` auto-enables admin fallback for platform
        ecosystems (``_is_platform_ecosystem`` → ``is_platform=True``). So a
        *platform-form donation* — which lands in the admin pool — serves every
        platform ecosystem and its agents, exactly as platform credentials
        cascade; a *tenant* ecosystem inherits nothing and sees only its own
        (ecosystem-form) donations. Fail-CLOSED: any error → False (no cascade).
        """
        try:
            from modules.services.credential_service import _is_platform_ecosystem

            return bool(_is_platform_ecosystem(self.db, self.ecosystem_id))
        except Exception:
            return False

    def _selectable_rows(self, provider: str) -> List[ProviderKeyPool]:
        """Candidate rows for (ecosystem, provider), best-first. Isolated so the
        selection logic is unit-testable without a live DB.

        Cascades like every other credential: a platform ecosystem also draws on
        the admin/platform pool (see ``_inherits_platform_pool``), so a platform
        donation reaches all platform ecosystems. The ecosystem's OWN keys are
        preferred over the inherited platform keys."""
        from modules.constants import ADMIN_ECOSYSTEM_ID

        eco_ids = {self.ecosystem_id}
        if self.ecosystem_id != ADMIN_ECOSYSTEM_ID and self._inherits_platform_pool():
            eco_ids.add(ADMIN_ECOSYSTEM_ID)

        rows = (
            self.db.query(ProviderKeyPool)
            .filter(
                ProviderKeyPool.ecosystem_id.in_(eco_ids),
                ProviderKeyPool.provider == provider,
                ProviderKeyPool.status.in_(SELECTABLE_STATUSES),
            )
            .all()
        )
        # Order deterministically in Python (robust across DB NULL-ordering):
        # own ecosystem before the inherited platform pool, then priority asc,
        # then most credits first (NULL balances last), then id asc.
        def sort_key(r: ProviderKeyPool):
            own_rank = 0 if r.ecosystem_id == self.ecosystem_id else 1
            bal = r.balance_usd
            bal_rank = -float(bal) if bal is not None else float("inf")
            return (own_rank, int(r.priority or 100), bal_rank, int(r.id or 0))

        return sorted(rows, key=sort_key)

    def _resolve_secret(self, namespace: str, identifier: str) -> Optional[str]:
        """Decrypt the plaintext api_key from the credential store."""
        from modules.services.credential_service import UnifiedCredentialService

        svc = (
            self._cred_factory(self.db, self.ecosystem_id)
            if self._cred_factory is not None
            else UnifiedCredentialService(self.db, ecosystem_id=self.ecosystem_id)
        )
        try:
            cred = svc.get_credential(namespace=namespace, identifier=identifier)
        except Exception as e:  # noqa: BLE001
            logger.warning("Failed to resolve donated key %s/%s: %s", namespace, identifier, e)
            return None
        if not cred:
            return None
        return cred.get("api_key") or cred.get("value")

    def active_key(self, provider: str) -> Optional[ResolvedPoolKey]:
        """The best resolvable donated key for this ecosystem+provider, or None
        if the toggle is off or nothing healthy resolves.

        This is what key resolution consults when the primary key is failing.
        Pure DB + one credential decrypt — no LLM.
        """
        if not self.is_enabled():
            return None
        for row in self._selectable_rows(provider):
            api_key = self._resolve_secret(row.secret_namespace, row.secret_identifier)
            if api_key:
                return ResolvedPoolKey(
                    pool_id=int(row.id),
                    secret_identifier=row.secret_identifier,
                    api_key=api_key,
                    provider=row.provider,
                    balance_usd=float(row.balance_usd) if row.balance_usd is not None else None,
                )
            logger.warning("Pool key %s has no resolvable secret; skipping", row.id)
        return None

    def active_validated_key(self, provider: str) -> Optional[ResolvedPoolKey]:
        """Like ``active_key``, but health-checks each candidate against the
        provider's credential endpoint, cascading through the queue until one
        works — demoting dead keys so they drop out. This is the failover path:
        *"check through the queue of donated keys until one works."*
        Deterministic, no LLM.

        A key validated within ``HEALTH_FRESHNESS_S`` is trusted without
        re-probing, so a sustained primary outage doesn't hammer ``/credits`` on
        every resolution. A failed probe demotes the key; the Phase-4 health beat
        can reactivate it if the failure was a transient blip.
        """
        if not self.is_enabled():
            return None
        for row in self._selectable_rows(provider):
            api_key = self._resolve_secret(row.secret_namespace, row.secret_identifier)
            if not api_key:
                continue
            if (
                row.status == "active"
                and self._is_fresh(getattr(row, "last_checked_at", None))
                and not _balance_exhausted(getattr(row, "balance_usd", None))
            ):
                return self._to_resolved(row, api_key)
            ok, balance = self._probe_key(provider, api_key)
            if ok and _balance_exhausted(balance):
                # Valid key but out of money — demote so it stops masking the
                # outage, and keep cascading to the next funded key.
                self.mark_failed(
                    row.secret_identifier,
                    reason="credit_exhausted",
                    detail="donated key out of credits (balance<=0)",
                )
                continue
            if ok:
                self._record_health(int(row.id), balance)
                return self._to_resolved(row, api_key, balance)
            self.mark_failed(
                row.secret_identifier,
                reason="health_check_failed",
                detail="validation probe failed",
            )
        return None

    def _is_fresh(self, last_checked_at) -> bool:
        if not last_checked_at:
            return False
        try:
            return (_utcnow() - last_checked_at).total_seconds() < HEALTH_FRESHNESS_S
        except Exception:
            return False

    def _probe_key(self, provider: str, api_key: str):
        """(ok, balance_usd) health probe for a candidate key. Providers without
        a wired probe return (True, None) — we don't block on what we can't
        verify."""
        if provider == "openrouter":
            return _probe_openrouter_key(api_key)
        return True, None

    def _record_health(self, pool_id: int, balance) -> None:
        row = self.db.query(ProviderKeyPool).filter(ProviderKeyPool.id == pool_id).first()
        if row is None:
            return
        row.last_checked_at = _utcnow()
        if balance is not None:
            row.balance_usd = balance
        if row.status != "active":
            row.status = "active"
        self.db.add(row)
        self.db.commit()

    def _to_resolved(self, row, api_key: str, balance=None) -> ResolvedPoolKey:
        bal = balance
        if bal is None and row.balance_usd is not None:
            bal = float(row.balance_usd)
        return ResolvedPoolKey(
            pool_id=int(row.id),
            secret_identifier=row.secret_identifier,
            api_key=api_key,
            provider=row.provider,
            balance_usd=bal,
        )

    # ------------------------------------------------------------------
    # Failure / rotation (deterministic)
    # ------------------------------------------------------------------
    def mark_failed(self, secret_identifier: str, *, reason: str, detail: Optional[str] = None) -> None:
        """Demote a key out of selection (exhausted/auth_failed) + log the event."""
        status = "exhausted" if reason.startswith("credit") else "auth_failed"
        row = (
            self.db.query(ProviderKeyPool)
            .filter(
                ProviderKeyPool.ecosystem_id == self.ecosystem_id,
                ProviderKeyPool.secret_identifier == secret_identifier,
            )
            .first()
        )
        provider = row.provider if row else "unknown"
        if row is not None:
            row.status = status
            row.last_error = (detail or reason)[:1000]
            self.db.add(row)
        self._record_event(provider, from_ref=secret_identifier, to_ref=None, reason=reason, detail=detail)
        self.db.commit()

    def rotate(
        self,
        provider: str,
        *,
        failed_secret_identifier: Optional[str],
        reason: str,
        detail: Optional[str] = None,
    ) -> Optional[ResolvedPoolKey]:
        """Deterministically rotate: demote the failed key (if any), then return
        the next selectable key — or None if the queue is dry.

        ``failed_secret_identifier`` is None when the platform/ecosystem PRIMARY
        key failed (no pool row to demote): we just promote the top donated key.
        No LLM.
        """
        if failed_secret_identifier:
            self.mark_failed(failed_secret_identifier, reason=reason, detail=detail)
        nxt = self.active_key(provider)
        if nxt is not None:
            self._record_event(
                provider,
                from_ref=failed_secret_identifier or "primary",
                to_ref=nxt.secret_identifier,
                reason=reason,
                detail=detail,
            )
            self._mark_used(nxt.pool_id)
            self.db.commit()
        return nxt

    def _mark_used(self, pool_id: int) -> None:
        row = self.db.query(ProviderKeyPool).filter(ProviderKeyPool.id == pool_id).first()
        if row is not None:
            row.last_used_at = _utcnow()
            self.db.add(row)

    def _record_event(self, provider: str, *, from_ref, to_ref, reason, detail) -> None:
        self.db.add(
            ProviderKeyRotationEvent(
                ecosystem_id=self.ecosystem_id,
                provider=provider,
                from_ref=from_ref,
                to_ref=to_ref,
                reason=reason,
                detail=(detail or None),
            )
        )

    # ------------------------------------------------------------------
    # Intake / admin
    # ------------------------------------------------------------------
    def record_donation(
        self,
        provider: str,
        api_key: str,
        *,
        donor_label: Optional[str] = None,
        balance_usd: Optional[float] = None,
        priority: int = 100,
    ) -> ProviderKeyPool:
        """Store a donated key (encrypted) + enqueue a pool row (status=active).

        The caller validates the key first (health check). The key goes into
        UnifiedCredentialService; only a pointer lands in the pool row.
        """
        from modules.services.credential_service import UnifiedCredentialService

        identifier = uuid.uuid4().hex
        svc = (
            self._cred_factory(self.db, self.ecosystem_id)
            if self._cred_factory is not None
            else UnifiedCredentialService(self.db, ecosystem_id=self.ecosystem_id)
        )
        svc.store_credential(
            namespace=CREDENTIAL_NAMESPACE,
            identifier=identifier,
            shape_type="api_key",
            values={"api_key": api_key},
        )
        row = ProviderKeyPool(
            ecosystem_id=self.ecosystem_id,
            provider=provider,
            secret_namespace=CREDENTIAL_NAMESPACE,
            secret_identifier=identifier,
            status="active",
            priority=priority,
            balance_usd=balance_usd,
            donor_label=(donor_label or "anon"),
            last_checked_at=_utcnow(),
        )
        self.db.add(row)
        self.db.commit()
        logger.info(
            "Recorded donated %s key for ecosystem %s (pool_id=%s)",
            provider, self.ecosystem_id, getattr(row, "id", "?"),
        )
        return row

    def list_pool(self, provider: Optional[str] = None) -> List[ProviderKeyPool]:
        q = self.db.query(ProviderKeyPool).filter(ProviderKeyPool.ecosystem_id == self.ecosystem_id)
        if provider:
            q = q.filter(ProviderKeyPool.provider == provider)
        return q.order_by(ProviderKeyPool.priority.asc(), ProviderKeyPool.id.asc()).all()

    def set_status(self, pool_id: int, status: str) -> bool:
        """Admin lever: revoke / reactivate a key (e.g. after a refund)."""
        row = (
            self.db.query(ProviderKeyPool)
            .filter(ProviderKeyPool.id == pool_id, ProviderKeyPool.ecosystem_id == self.ecosystem_id)
            .first()
        )
        if row is None:
            return False
        row.status = status
        self.db.add(row)
        self.db.commit()
        return True

    # ------------------------------------------------------------------
    # Health / recovery + admin inspection (Phase 4)
    # ------------------------------------------------------------------
    def _masked_row(self, row: ProviderKeyPool) -> dict:
        """Admin-safe view of a pool row — NEVER the plaintext key (only a
        last-6-of-identifier handle to disambiguate rows)."""
        return {
            "id": int(row.id),
            "provider": row.provider,
            "status": row.status,
            "priority": int(row.priority) if row.priority is not None else None,
            "balance_usd": float(row.balance_usd) if row.balance_usd is not None else None,
            "donor_label": row.donor_label,
            "ref": ("…" + row.secret_identifier[-6:]) if row.secret_identifier else None,
            "last_checked_at": row.last_checked_at.isoformat() if row.last_checked_at else None,
            "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
            "last_error": row.last_error,
        }

    def list_pool_masked(self, provider: Optional[str] = None) -> List[dict]:
        """Admin pool listing (masked) for the management view."""
        return [self._masked_row(r) for r in self.list_pool(provider)]

    def get_key_masked(self, pool_id: int) -> Optional[dict]:
        """Masked single pool row by id (ecosystem-scoped), or None."""
        row = (
            self.db.query(ProviderKeyPool)
            .filter(ProviderKeyPool.id == pool_id, ProviderKeyPool.ecosystem_id == self.ecosystem_id)
            .first()
        )
        return self._masked_row(row) if row is not None else None

    def health_check(self, *, only_recoverable: bool = True, provider: Optional[str] = None) -> dict:
        """Re-probe pool keys: RECOVER down keys that now pass, and DEMOTE active
        keys that have run out of money. The periodic recovery+exhaustion beat.
        Deterministic, no LLM.

        Two directions:
          - DOWN keys (exhausted/auth_failed) that now pass + have funds →
            reactivated (a transient blip that demoted a good key self-heals).
          - ACTIVE keys whose probe shows balance<=0 → demoted to ``exhausted``.
            A $0 balance is a DEFINITIVE out-of-money signal (not a transient
            blip), so demoting on it is safe — and it's what lets an exhausted
            donated key stop masking the outage (an active $0 key keeps
            ``has_pool_failover`` True, so the degradation monitor floors the
            provider score and nothing ever surfaces).

        It still does NOT demote an active key on a mere probe FAILURE (transient
        blip) — only on a confirmed $0 balance. The live failover path drops dead
        keys on use; this beat is the idle-safe catch.
        """
        checked = reactivated = exhausted = 0
        rows = self.list_pool(provider)
        for row in rows:
            if row.status == "revoked":
                continue
            is_down = row.status not in ("active", "untested")
            api_key = self._resolve_secret(row.secret_namespace, row.secret_identifier)
            if not api_key:
                continue
            ok, balance = self._probe_key(row.provider, api_key)
            checked += 1
            if ok and _balance_exhausted(balance):
                # Valid key, no money left. Demote so it stops masking the outage
                # (an active $0 key keeps has_pool_failover True → the monitor
                # floors the score → nothing surfaces). A $0 balance is definitive
                # — unlike a transient probe failure — so demoting an ACTIVE key on
                # it is safe.
                if row.status != "exhausted":
                    self.mark_failed(
                        row.secret_identifier,
                        reason="credit_exhausted",
                        detail="donated key out of credits (balance<=0)",
                    )
                    exhausted += 1
            elif ok and is_down:
                # A previously-down key that now has funds → reactivate.
                self._record_health(int(row.id), balance)  # -> active + balance + last_checked
                reactivated += 1
            # else: funded+active (no-op) OR probe-failed (leave as-is — a transient
            # blip must never demote an active key; the live path drops dead keys).
        return {"total": len(rows), "checked": checked, "reactivated": reactivated, "exhausted": exhausted}

    def retest_key(self, pool_id: int) -> Optional[dict]:
        """Admin manual re-test of ONE key: probe + reconcile BOTH directions
        (reactivate on pass, demote on fail). Returns the masked row, or None if
        not found. A revoked key is left revoked — operator intent wins."""
        row = (
            self.db.query(ProviderKeyPool)
            .filter(ProviderKeyPool.id == pool_id, ProviderKeyPool.ecosystem_id == self.ecosystem_id)
            .first()
        )
        if row is None:
            return None
        if row.status == "revoked":
            return self._masked_row(row)
        api_key = self._resolve_secret(row.secret_namespace, row.secret_identifier)
        if not api_key:
            self.mark_failed(row.secret_identifier, reason="health_check_failed", detail="secret unresolvable")
        else:
            ok, balance = self._probe_key(row.provider, api_key)
            if ok:
                self._record_health(int(row.id), balance)
            else:
                self.mark_failed(row.secret_identifier, reason="health_check_failed", detail="manual re-test failed")
        self.db.refresh(row)
        return self._masked_row(row)


def _provider_circuit_in_failover(db: Session, provider: str, ecosystem_id: Optional[int]) -> bool:
    """True when a PERSISTENT ``ProviderCircuitBreaker`` for ``provider`` is open
    or half_open for this ecosystem (or platform-wide, ``ecosystem_id IS NULL``).

    Unlike the in-process auth/budget cooldown (``provider_in_failover_state``),
    which only stays armed under sustained call volume and lapses after ~60s of
    idle, this DB circuit survives quiet periods. Consulting it keeps the donated
    key serving a LOW-VOLUME platform (turns >60s apart) instead of lapsing back
    to the broke primary between calls — the gap that froze a recovered platform
    once its catch-up burst drained. Fail-CLOSED (any error -> False)."""
    try:
        from sqlalchemy import or_
        from modules.models import ProviderCircuitBreaker

        row = (
            db.query(ProviderCircuitBreaker.id)
            .filter(
                ProviderCircuitBreaker.provider == provider,
                ProviderCircuitBreaker.state.in_(("open", "half_open")),
                or_(
                    ProviderCircuitBreaker.ecosystem_id == ecosystem_id,
                    ProviderCircuitBreaker.ecosystem_id.is_(None),
                ),
            )
            .first()
        )
        return row is not None
    except Exception:
        return False


def apply_donated_key_failover(
    db: Session,
    ecosystem_id: int,
    provider: str,
    *,
    in_failover_check: Optional[Callable[[str], bool]] = None,
    circuit_check: Optional[Callable[[Session, str, Optional[int]], bool]] = None,
    pool: Optional["ProviderKeyPoolService"] = None,
) -> Optional[ResolvedPoolKey]:
    """Decide whether to hand back a donated pool key for ``provider`` in this
    ecosystem — the single entry point credential resolution calls.

    Returns a validated key ONLY when ALL hold:
      1. ``provider`` supports donated-key failover (``FAILOVER_PROVIDERS``),
      2. the ecosystem's ``donated_keys.enabled`` toggle is on,
      3. the primary is in failover state by EITHER signal — the ephemeral
         in-process auth/budget cooldown (``provider_in_failover_state``) OR a
         PERSISTENT open/half_open ``ProviderCircuitBreaker`` — so a quiet
         platform keeps serving via the donated key instead of lapsing back to
         the broke primary once the 60s cooldown expires, and
      4. a health-validated pool key exists.

    Otherwise returns ``None`` and the caller keeps the primary key unchanged.

    **Fail-safe:** any exception returns ``None`` so a bug here can never break
    primary credential resolution — the feature is strictly additive. ``pool``
    and ``in_failover_check`` are injectable for testing.
    """
    try:
        if provider not in FAILOVER_PROVIDERS:
            return None
        svc = pool or ProviderKeyPoolService(db, ecosystem_id)
        if not svc.is_enabled():
            return None
        check = in_failover_check
        if check is None:
            from modules.providers.litellm_prefix_guard import provider_in_failover_state
            check = provider_in_failover_state
        circ = circuit_check if circuit_check is not None else _provider_circuit_in_failover
        # Either signal means the primary is failing: the ephemeral cooldown (set
        # by recent 401/402s, but only while calls keep flowing) OR the persistent
        # open circuit (survives idle). Consulting both is what makes the donated
        # key serve a quiet platform, not just one mid-burst.
        if not (check(provider) or circ(db, provider, ecosystem_id)):
            return None
        return svc.active_validated_key(provider)
    except Exception as e:  # noqa: BLE001 — never let failover break key resolution
        logger.warning("[KEY_POOL] donated-key failover skipped (fail-safe): %s", e)
        return None


# ---------------------------------------------------------------------------
# Circuit-guard integration: "is a working pool failover key available?"
# ---------------------------------------------------------------------------

# Cheap cross-call cache for the hot LLM-guard path. The guard runs on every
# LLM call; this keeps the pool lookup in-memory and refreshes every few seconds.
_POOL_FAILOVER_CACHE: dict = {}
_POOL_FAILOVER_TTL_S = 20.0


def has_pool_failover(provider: str, ecosystem_id: int) -> bool:
    """Does ``ecosystem_id`` have donated keys ENABLED and at least one
    SELECTABLE pool key for ``provider``?

    The LLM circuit guard calls this: when it's True, the auth/budget
    short-circuit is SKIPPED so the resolved donated key can actually serve
    (otherwise the guard fails the call fast on the primary's cooldown, blocking
    the very call that recovers the platform). Cached + **fail-CLOSED** (False on
    any error), so a bug here can never disable the guard's protection.
    """
    if not ecosystem_id or provider not in FAILOVER_PROVIDERS:
        return False
    import time

    key = (int(ecosystem_id), provider)
    now = time.time()
    hit = _POOL_FAILOVER_CACHE.get(key)
    if hit is not None and hit[1] > now:
        return hit[0]
    ok = False
    try:
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            svc = ProviderKeyPoolService(db, ecosystem_id)
            ok = bool(svc.is_enabled() and svc._selectable_rows(provider))
        finally:
            db.close()
    except Exception:
        ok = False
    _POOL_FAILOVER_CACHE[key] = (ok, now + _POOL_FAILOVER_TTL_S)
    return ok


def provider_served_by_donated_pool(
    provider: Optional[str], ecosystem_id: Optional[int]
) -> bool:
    """Canonical donated-key awareness check used across the recovery surface.

    True when a healthy donated pool key is serving ``provider`` for this
    ecosystem (a platform/None context resolves to the admin ecosystem).

    Consumers use it to AVOID treating the primary's open/half-open circuit as a
    hard outage — the donated key serves past it via failover, so:
      - the dispatcher pre-execution guard must not skip the task (#1081),
      - the threshold monitor must not re-degrade the provider (#1077),
      - the degradation summary must not flag a blocking provider issue (#1083+).

    openrouter-scoped, fail-CLOSED (any error → False), so a pool bug can never
    make a genuinely-dead provider look healthy.
    """
    if "openrouter" not in (provider or ""):
        return False
    try:
        from modules.constants import ADMIN_ECOSYSTEM_ID

        return bool(has_pool_failover("openrouter", ecosystem_id or ADMIN_ECOSYSTEM_ID))
    except Exception:
        return False


def invalidate_pool_failover_cache(
    ecosystem_id: Optional[int] = None, provider: Optional[str] = None
) -> None:
    """Drop cached ``has_pool_failover`` results so a just-donated key is visible
    to the guard immediately (called from the donate path) rather than after the
    TTL."""
    if ecosystem_id is None and provider is None:
        _POOL_FAILOVER_CACHE.clear()
        return
    for k in list(_POOL_FAILOVER_CACHE.keys()):
        if (ecosystem_id is None or k[0] == int(ecosystem_id)) and (
            provider is None or k[1] == provider
        ):
            _POOL_FAILOVER_CACHE.pop(k, None)


def clear_provider_degradation(db: Session, ecosystem_id: int, provider: str) -> dict:
    """On a validated donation, lift this ecosystem's degraded POSTURE so ambient
    agent work resumes immediately — resolve its ``llm_provider_health``
    DegradationState rows. Deterministic, no LLM, never raises.

    Deliberately narrow: it does NOT clear the in-process failover cooldowns
    (those are the donated-key failover TRIGGER) and does NOT force-close circuit
    breakers (those re-close on the first successful pool-key call). It only
    lifts the degradation gate that pauses autonomous work; if the provider is
    still genuinely unhealthy the recovery beat will re-degrade.
    """
    resolved = 0
    try:
        from modules.models import DegradationState

        rows = (
            db.query(DegradationState)
            .filter(
                DegradationState.entity_id == int(ecosystem_id),
                DegradationState.threshold_key.like("%llm_provider_health%"),
                DegradationState.recovered_at.is_(None),
            )
            .all()
        )
        for d in rows:
            d.status = "healthy"
            d.recovered_at = _utcnow()
            db.add(d)
            resolved += 1
        if resolved:
            db.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("[KEY_POOL] clear_provider_degradation skipped for eco %s: %s", ecosystem_id, e)
        try:
            db.rollback()
        except Exception:
            pass
    return {"degradations_resolved": resolved}
