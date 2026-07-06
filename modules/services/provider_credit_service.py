"""
Provider Credit Service

Queries and caches provider credit/balance information where APIs are available.
Provides proactive warnings before credit exhaustion to prevent cascading failures.

DYNAMIC DESIGN:
- Providers are discovered from CascadingConfigManager (not hardcoded)
- Credit check implementations are registered per-provider
- Only providers with credit API support get checked
- New provider support can be added via the _CREDIT_CHECKERS registry

Provider Credit API Support:
- OpenRouter: Full support (credits API at /api/v1/auth/key)
- Anthropic: Not available (no real-time credits API)
- OpenAI: Not available (usage API requires org-level access)
- Others: Added dynamically as APIs become available
"""

import logging
import httpx
from datetime import datetime, timezone, timedelta
from typing import Any, Callable, Dict, Optional, Awaitable, Tuple
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID


logger = logging.getLogger(__name__)


@dataclass
class CreditStatus:
    """
    Outcome of probing a provider's credential/health endpoint.

    Originally narrow ("credit balance for a provider") — now broadened to
    "what the external API tells us about this credential" because not every
    provider exposes a dollar balance, but most expose at least an auth probe
    and many expose a non-USD quota (ElevenLabs characters, Google requests).

    Field guide:
      * ``known`` — did we get *any* useful answer? False means the probe
        itself failed (network, timeout, missing key). Callers treating
        ``known=False`` as "the provider is dead" would be wrong — it means
        "we couldn't tell, don't update your belief."
      * ``reachable`` / ``auth_valid`` — separate signals so callers can
        distinguish "the host didn't answer" from "the host answered with
        401". Both default to ``None`` (= unknown) for back-compat with
        callers that only care about the USD balance.
      * ``remaining_usd`` / ``total_usd`` / ``usage_usd`` — USD-denominated
        balance (OpenRouter, Stripe-style). Left ``None`` for providers
        whose quota is not dollar-denominated.
      * ``quota_remaining`` / ``quota_limit`` / ``quota_unit`` — generic
        unit-agnostic counter for providers with non-USD quotas
        (ElevenLabs character pool, HeyGen video minutes, etc.). Pair each
        numeric field with ``quota_unit`` so consumers can render
        meaningfully without per-provider special-casing.
      * ``tier`` — provider-side plan name (e.g. ElevenLabs "starter").
      * ``ecosystem_id`` — which tenant's credential was probed (None means
        the platform-admin credential).
    """
    known: bool
    provider: str = ""
    ecosystem_id: Optional[int] = None
    reachable: Optional[bool] = None
    auth_valid: Optional[bool] = None
    # USD-denominated balance (when the provider exposes one)
    remaining_usd: Optional[float] = None
    total_usd: Optional[float] = None
    usage_usd: Optional[float] = None
    # Generic non-USD quota
    quota_remaining: Optional[int] = None
    quota_limit: Optional[int] = None
    quota_unit: Optional[str] = None
    # Plan / tier metadata
    tier: Optional[str] = None
    # Rate-limit metadata
    rate_limit_requests: Optional[int] = None
    rate_limit_interval: Optional[str] = None
    # Diagnostics
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    error: Optional[str] = None

    @property
    def has_capacity(self) -> bool:
        """
        True when the probe found positive headroom of any kind.

        Used by the circuit-breaker verify-before-trip path: it doesn't care
        what the unit is, just whether the provider has *anything* left. A
        USD balance and a character quota are equally good evidence that a
        per-call "insufficient credits" / quota error is per-call, not
        provider exhaustion.
        """
        if self.remaining_usd is not None and self.remaining_usd > 0:
            return True
        if self.quota_remaining is not None and self.quota_remaining > 0:
            return True
        return False


class ProviderCreditService:
    """
    Service for checking provider credit balances.

    DYNAMIC PROVIDER DISCOVERY:
    - Providers are discovered from CascadingConfigManager
    - Only providers in _CREDIT_CHECKERS registry have credit APIs
    - New providers can be supported by adding to the registry

    Caches results to avoid excessive API calls. Cache TTL is 5 minutes.
    """

    CACHE_TTL_MINUTES = 5

    # Thresholds for warnings
    LOW_CREDIT_USD = 5.0  # Warn when below $5
    CRITICAL_CREDIT_USD = 1.0  # Critical when below $1

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id or ADMIN_ECOSYSTEM_ID
        self._cache: Dict[str, CreditStatus] = {}
        self._config_manager = None

    @property
    def config_manager(self):
        """Lazy load cascading config manager."""
        if self._config_manager is None:
            from modules.cascading_config import CascadingConfigManager
            self._config_manager = CascadingConfigManager()
        return self._config_manager

    def _get_available_providers(self) -> list:
        """
        Get list of providers available in the ecosystem.

        Queries CascadingConfigManager for dynamically configured providers.
        """
        try:
            settings = self.config_manager.get_all_settings_for_ecosystem(
                self.ecosystem_id
            )
            provider_configs = settings.get("provider_configs", {})

            return [
                provider_name
                for provider_name, config in provider_configs.items()
                if config.get("is_enabled", True)
            ]
        except Exception as e:
            logger.warning(f"[CREDITS] Error getting available providers: {e}")
            return []

    def _get_credit_checker(self, provider: str) -> Optional[Callable]:
        """
        Get the credit check function for a provider if available.

        Returns None if provider doesn't support credit checking.
        This registry pattern allows new providers to be added without
        modifying the main check_credits method.
        """
        # Registry of providers with credit API support
        # Maps provider name to the method that checks credits
        credit_checkers = {
            "openrouter": self._check_openrouter_credits,
            # Add new providers here as their APIs become available:
            # "anthropic": self._check_anthropic_credits,
            # "openai": self._check_openai_credits,
        }
        return credit_checkers.get(provider)

    def _get_api_key(self, provider: str) -> Optional[str]:
        """
        Get API key for a provider via the unified secret store, respecting
        the tenant scope this service was constructed with.

        ``EcosystemAPIKeyManager.get_api_key`` already cascades a tenant
        without its own credential up to the admin ecosystem, so passing
        ``self.ecosystem_id`` does the right thing in both modes:
          * platform-scope probes (constructed with ``ecosystem_id=None``
            or ``ADMIN_ECOSYSTEM_ID``) read the admin credential directly;
          * tenant-scope probes (constructed with a tenant id) read the
            tenant's override if present, else fall back to admin.

        Earlier this method hardcoded ``ADMIN_ECOSYSTEM_ID``, which silently
        broke the per-tenant scope: the service accepted an ecosystem_id in
        its constructor and used it for "what providers are configured" but
        always probed the admin credentials. A tenant with its own key for
        a provider would have been probed against the wrong account.
        """
        try:
            from modules.ecosystem_api_keys import EcosystemAPIKeyManager

            return EcosystemAPIKeyManager.get_api_key(
                self.db, self.ecosystem_id, provider
            )
        except Exception as e:
            logger.warning(f"[CREDITS] Failed to get API key for {provider}: {e}")
            return None

    def _is_cache_valid(self, provider: str) -> bool:
        """Check if cached status is still valid."""
        if provider not in self._cache:
            return False

        cached = self._cache[provider]
        age = datetime.now(timezone.utc) - cached.checked_at
        return age < timedelta(minutes=self.CACHE_TTL_MINUTES)

    async def check_credits(self, provider: str) -> CreditStatus:
        """
        Check credit balance for a provider.

        Uses registry pattern - only providers with known credit APIs
        are checked. Others return unknown status.

        Args:
            provider: Provider name (discovered from config, not hardcoded)

        Returns:
            CreditStatus with balance information
        """
        # Check cache first
        if self._is_cache_valid(provider):
            return self._cache[provider]

        # Look up the credit checker for this provider
        checker = self._get_credit_checker(provider)

        if checker:
            # Provider has a credit API - use it
            status = await checker()
        else:
            # Provider doesn't have a credit API (or we don't support it yet)
            status = CreditStatus(
                known=False,
                provider=provider,
                error="Provider does not support credit balance queries",
            )

        # Cache the result
        self._cache[provider] = status
        return status

    async def _check_openrouter_credits(self) -> CreditStatus:
        """
        Check OpenRouter credit balance.

        Uses ``/api/v1/credits`` as the authoritative source — it returns
        ``total_credits`` (amount purchased) and ``total_usage`` (amount
        spent) in plain dollars. ``/api/v1/auth/key`` is consulted only
        for rate-limit metadata.

        Earlier versions queried ``/api/v1/auth/key`` and derived the
        balance from its ``limit``/``usage`` fields. That failed on the
        common credit-purchase account: ``limit`` is ``null`` unless the
        user explicitly set a programmatic spend cap, so ``remaining_usd``
        came back ``None`` and the rest of the platform had no way to tell
        whether credits remained. The old code also treated ``usage`` as
        micro-dollars (``/1_000_000``); both endpoints return plain USD.

        These bugs combined to make the circuit breaker trust an HTTP 402
        "Insufficient credits" error as proof of provider exhaustion even
        when the account still had a positive balance. A single expensive
        call exceeding what was left would then take the whole provider
        offline platform-wide.
        """
        api_key = self._get_api_key("openrouter")

        if not api_key:
            return CreditStatus(
                known=False,
                provider="openrouter",
                error="No API key configured for OpenRouter",
            )

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                credits_resp = await client.get(
                    "https://openrouter.ai/api/v1/credits",
                    headers={"Authorization": f"Bearer {api_key}"},
                )

                if credits_resp.status_code != 200:
                    return CreditStatus(
                        known=False,
                        provider="openrouter",
                        error=(
                            f"/credits returned {credits_resp.status_code}: "
                            f"{credits_resp.text[:200]}"
                        ),
                    )

                credits_data = credits_resp.json().get("data", {}) or {}
                total_credits = credits_data.get("total_credits")
                total_usage = credits_data.get("total_usage")

                if total_credits is None or total_usage is None:
                    return CreditStatus(
                        known=False,
                        provider="openrouter",
                        error=(
                            "/credits returned unexpected shape: "
                            f"{credits_resp.text[:200]}"
                        ),
                    )

                remaining_usd = max(0.0, float(total_credits) - float(total_usage))

                rate_limit_requests = None
                rate_limit_interval = None
                try:
                    key_resp = await client.get(
                        "https://openrouter.ai/api/v1/auth/key",
                        headers={"Authorization": f"Bearer {api_key}"},
                    )
                    if key_resp.status_code == 200:
                        key_data = key_resp.json().get("data", {}) or {}
                        rl = key_data.get("rate_limit") or {}
                        rate_limit_requests = rl.get("requests")
                        rate_limit_interval = rl.get("interval")
                except Exception:  # noqa: BLE001 — best-effort metadata
                    pass

                return CreditStatus(
                    known=True,
                    remaining_usd=remaining_usd,
                    total_usd=float(total_credits),
                    usage_usd=float(total_usage),
                    rate_limit_requests=rate_limit_requests,
                    rate_limit_interval=rate_limit_interval,
                    provider="openrouter",
                )

        except Exception as e:  # noqa: BLE001 — provider API may be transient
            logger.warning(f"[CREDITS] Failed to check OpenRouter credits: {e}")
            return CreditStatus(
                known=False,
                provider="openrouter",
                error=str(e),
            )

    # NOTE: Anthropic and OpenAI don't have real-time credits APIs.
    # When/if they add such APIs, add implementations here and register them
    # in _get_credit_checker(). The registry pattern makes this extensible.

    async def should_warn(self, provider: str) -> Optional[str]:
        """
        Check if credits are low and return a warning message.

        Args:
            provider: Provider to check

        Returns:
            Warning message if credits are low, None otherwise
        """
        status = await self.check_credits(provider)

        if not status.known or status.remaining_usd is None:
            return None

        if status.remaining_usd < self.CRITICAL_CREDIT_USD:
            return (
                f"CRITICAL: {provider} credits nearly exhausted: "
                f"${status.remaining_usd:.2f} remaining"
            )
        elif status.remaining_usd < self.LOW_CREDIT_USD:
            return (
                f"WARNING: {provider} credits low: "
                f"${status.remaining_usd:.2f} remaining"
            )

        return None

    async def get_all_provider_credits(self) -> Dict[str, CreditStatus]:
        """
        Check credits for all configured providers in the ecosystem.

        Uses dynamic provider discovery from CascadingConfigManager.

        Returns:
            Dict mapping provider names to their credit status
        """
        # Get providers from cascading config (dynamic, not hardcoded)
        available_providers = self._get_available_providers()

        results = {}
        for provider in available_providers:
            results[provider] = await self.check_credits(provider)

        return results

    async def check_all_and_warn(self) -> Dict[str, Any]:
        """
        Check all provider credits and return warnings.

        This is useful for periodic health checks.

        Returns:
            Dict with warnings for any low-credit providers
        """
        all_credits = await self.get_all_provider_credits()

        warnings = []
        critical = []

        for provider, status in all_credits.items():
            if not status.known or status.remaining_usd is None:
                continue

            if status.remaining_usd < self.CRITICAL_CREDIT_USD:
                critical.append({
                    "provider": provider,
                    "remaining_usd": status.remaining_usd,
                    "message": f"CRITICAL: ${status.remaining_usd:.2f} remaining",
                })
            elif status.remaining_usd < self.LOW_CREDIT_USD:
                warnings.append({
                    "provider": provider,
                    "remaining_usd": status.remaining_usd,
                    "message": f"WARNING: ${status.remaining_usd:.2f} remaining",
                })

        return {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "providers_checked": len(all_credits),
            "critical": critical,
            "warnings": warnings,
            "healthy": len(critical) == 0,
        }

    def clear_cache(self, provider: Optional[str] = None) -> None:
        """
        Clear the credit cache.

        Args:
            provider: Specific provider to clear, or None for all
        """
        if provider:
            self._cache.pop(provider, None)
        else:
            self._cache.clear()


# ---------------------------------------------------------------------------
# Sync probe registry for callers that can't await.
#
# The circuit-breaker path is sync and runs inside both FastAPI request handlers
# and Celery worker contexts where ``asyncio.run`` would deadlock. The integrity
# checks need a sync entry point too so they can probe many providers in a tight
# loop without an event-loop context. Each probe takes a credential string and
# returns a CreditStatus — no DB access, no service-locator gymnastics. The
# (provider, ecosystem_id) tuple is the cache key because tenants can have
# their own credentials (the cascade resolves them once via
# EcosystemAPIKeyManager).
# ---------------------------------------------------------------------------

_SYNC_CACHE: Dict[Tuple[str, Optional[int]], "CreditStatus"] = {}
_SYNC_CACHE_TTL = timedelta(seconds=30)


# Per-provider sync probes. Each takes (api_key, timeout_s) and returns
# a CreditStatus. They are pure HTTP — no DB, no SessionLocal.

def _probe_openrouter(api_key: str, timeout_s: float) -> CreditStatus:
    """
    OpenRouter: ``/api/v1/credits`` is the authoritative balance source.
    Returns ``total_credits`` / ``total_usage`` in plain USD.
    """
    try:
        with httpx.Client(timeout=timeout_s) as c:
            r = c.get(
                "https://openrouter.ai/api/v1/credits",
                headers={"Authorization": f"Bearer {api_key}"},
            )
            if r.status_code == 401 or r.status_code == 403:
                return CreditStatus(
                    known=True, provider="openrouter",
                    reachable=True, auth_valid=False,
                    error=f"openrouter rejected the key: HTTP {r.status_code}",
                )
            if r.status_code != 200:
                return CreditStatus(
                    known=False, provider="openrouter",
                    reachable=True,
                    error=f"/credits HTTP {r.status_code}: {r.text[:200]}",
                )
            data = r.json().get("data", {}) or {}
            total_credits = data.get("total_credits")
            total_usage = data.get("total_usage")
            if total_credits is None or total_usage is None:
                return CreditStatus(
                    known=False, provider="openrouter",
                    reachable=True, auth_valid=True,
                    error=f"unexpected /credits shape: {r.text[:200]}",
                )
            remaining = max(0.0, float(total_credits) - float(total_usage))
            return CreditStatus(
                known=True, provider="openrouter",
                reachable=True, auth_valid=True,
                remaining_usd=remaining,
                total_usd=float(total_credits),
                usage_usd=float(total_usage),
            )
    except Exception as e:  # noqa: BLE001
        return CreditStatus(
            known=False, provider="openrouter",
            reachable=False,
            error=f"openrouter probe raised: {e}",
        )


def _probe_elevenlabs(api_key: str, timeout_s: float) -> CreditStatus:
    """
    ElevenLabs: ``/v1/user/subscription`` returns ``tier``, ``character_count``
    (used), ``character_limit`` (cap). Quota is character-denominated, not USD,
    so we surface it via the ``quota_*`` fields with ``quota_unit='characters'``.
    """
    try:
        with httpx.Client(timeout=timeout_s) as c:
            r = c.get(
                "https://api.elevenlabs.io/v1/user/subscription",
                headers={"xi-api-key": api_key},
            )
            if r.status_code in (401, 403):
                return CreditStatus(
                    known=True, provider="elevenlabs",
                    reachable=True, auth_valid=False,
                    error=f"elevenlabs rejected the key: HTTP {r.status_code}",
                )
            if r.status_code != 200:
                return CreditStatus(
                    known=False, provider="elevenlabs",
                    reachable=True,
                    error=f"/v1/user/subscription HTTP {r.status_code}: {r.text[:200]}",
                )
            data = r.json() or {}
            used = data.get("character_count")
            limit = data.get("character_limit")
            remaining = max(0, int(limit) - int(used)) if (used is not None and limit is not None) else None
            return CreditStatus(
                known=True, provider="elevenlabs",
                reachable=True, auth_valid=True,
                tier=data.get("tier"),
                quota_remaining=remaining,
                quota_limit=int(limit) if limit is not None else None,
                quota_unit="characters",
            )
    except Exception as e:  # noqa: BLE001
        return CreditStatus(
            known=False, provider="elevenlabs",
            reachable=False,
            error=f"elevenlabs probe raised: {e}",
        )


def _probe_deepgram(api_key: str, timeout_s: float) -> CreditStatus:
    """
    Deepgram: ``/v1/projects`` returns the project list (auth probe). When a
    project is found, ``/v1/projects/{id}/balances`` lists per-project balances
    in USD. If multiple projects exist we sum their balances — most accounts
    have a single project so this is a no-op for the common case.
    """
    try:
        with httpx.Client(timeout=timeout_s) as c:
            r = c.get(
                "https://api.deepgram.com/v1/projects",
                headers={"Authorization": f"Token {api_key}"},
            )
            if r.status_code in (401, 403):
                return CreditStatus(
                    known=True, provider="deepgram",
                    reachable=True, auth_valid=False,
                    error=f"deepgram rejected the key: HTTP {r.status_code}",
                )
            if r.status_code != 200:
                return CreditStatus(
                    known=False, provider="deepgram",
                    reachable=True,
                    error=f"/v1/projects HTTP {r.status_code}: {r.text[:200]}",
                )
            projects = (r.json() or {}).get("projects") or []
            if not projects:
                # Auth worked but there are no projects to sum balances for.
                return CreditStatus(
                    known=True, provider="deepgram",
                    reachable=True, auth_valid=True,
                    error="auth ok but no projects on this account",
                )
            total_balance = 0.0
            seen_any_balance = False
            for p in projects:
                pid = p.get("project_id")
                if not pid:
                    continue
                try:
                    br = c.get(
                        f"https://api.deepgram.com/v1/projects/{pid}/balances",
                        headers={"Authorization": f"Token {api_key}"},
                    )
                    if br.status_code != 200:
                        continue
                    for bal in (br.json() or {}).get("balances", []) or []:
                        amt = bal.get("amount")
                        if amt is not None:
                            total_balance += float(amt)
                            seen_any_balance = True
                except Exception:  # noqa: BLE001 — best-effort per project
                    continue
            return CreditStatus(
                known=True, provider="deepgram",
                reachable=True, auth_valid=True,
                remaining_usd=total_balance if seen_any_balance else None,
                error=None if seen_any_balance else "auth ok but no balance entries returned",
            )
    except Exception as e:  # noqa: BLE001
        return CreditStatus(
            known=False, provider="deepgram",
            reachable=False,
            error=f"deepgram probe raised: {e}",
        )


def _probe_brave_search(api_key: str, timeout_s: float) -> CreditStatus:
    """
    Brave Search: no balance API. Uses a tiny search as an auth probe and
    *deliberately* swallows the quota burn — one search per 30-second cache
    window is acceptable, and the alternative is letting workloads hit a
    bad key without warning.
    """
    try:
        with httpx.Client(timeout=timeout_s) as c:
            r = c.get(
                "https://api.search.brave.com/res/v1/web/search",
                params={"q": "laborforge-credential-probe", "count": 1},
                headers={
                    "X-Subscription-Token": api_key,
                    "Accept": "application/json",
                },
            )
            if r.status_code in (401, 403):
                return CreditStatus(
                    known=True, provider="brave",
                    reachable=True, auth_valid=False,
                    error=f"brave rejected the key: HTTP {r.status_code}",
                )
            if r.status_code != 200:
                return CreditStatus(
                    known=False, provider="brave",
                    reachable=True,
                    error=f"/res/v1/web/search HTTP {r.status_code}: {r.text[:200]}",
                )
            return CreditStatus(
                known=True, provider="brave",
                reachable=True, auth_valid=True,
                error="auth ok; brave does not expose a quota endpoint",
            )
    except Exception as e:  # noqa: BLE001
        return CreditStatus(
            known=False, provider="brave",
            reachable=False,
            error=f"brave probe raised: {e}",
        )


def _probe_openai(api_key: str, timeout_s: float) -> CreditStatus:
    """
    OpenAI: ``/v1/models`` is the universal auth probe (works with any
    user-level key). No usable credit endpoint for user keys — org-level
    usage requires admin credentials we don't store.
    """
    try:
        with httpx.Client(timeout=timeout_s) as c:
            r = c.get(
                "https://api.openai.com/v1/models",
                headers={"Authorization": f"Bearer {api_key}"},
            )
            if r.status_code in (401, 403):
                return CreditStatus(
                    known=True, provider="openai",
                    reachable=True, auth_valid=False,
                    error=f"openai rejected the key: HTTP {r.status_code}",
                )
            if r.status_code != 200:
                return CreditStatus(
                    known=False, provider="openai",
                    reachable=True,
                    error=f"/v1/models HTTP {r.status_code}: {r.text[:200]}",
                )
            return CreditStatus(
                known=True, provider="openai",
                reachable=True, auth_valid=True,
                error="auth ok; openai does not expose a user-key balance endpoint",
            )
    except Exception as e:  # noqa: BLE001
        return CreditStatus(
            known=False, provider="openai",
            reachable=False,
            error=f"openai probe raised: {e}",
        )


def _probe_anthropic(api_key: str, timeout_s: float) -> CreditStatus:
    """
    Anthropic: ``/v1/models`` works as auth probe and requires the standard
    ``anthropic-version`` header. No user-key balance endpoint — the
    ``/v1/organizations/usage_report`` endpoint exists but requires admin
    keys which we don't store.
    """
    try:
        with httpx.Client(timeout=timeout_s) as c:
            r = c.get(
                "https://api.anthropic.com/v1/models",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                },
            )
            if r.status_code in (401, 403):
                return CreditStatus(
                    known=True, provider="anthropic",
                    reachable=True, auth_valid=False,
                    error=f"anthropic rejected the key: HTTP {r.status_code}",
                )
            if r.status_code != 200:
                return CreditStatus(
                    known=False, provider="anthropic",
                    reachable=True,
                    error=f"/v1/models HTTP {r.status_code}: {r.text[:200]}",
                )
            return CreditStatus(
                known=True, provider="anthropic",
                reachable=True, auth_valid=True,
                error="auth ok; anthropic does not expose a user-key balance endpoint",
            )
    except Exception as e:  # noqa: BLE001
        return CreditStatus(
            known=False, provider="anthropic",
            reachable=False,
            error=f"anthropic probe raised: {e}",
        )


def _probe_google(api_key: str, timeout_s: float) -> CreditStatus:
    """
    Google (Gemini / AI Studio): ``/v1beta/models`` works as auth probe.
    The key is supplied as the ``key`` query parameter, not a header.
    """
    try:
        with httpx.Client(timeout=timeout_s) as c:
            r = c.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"key": api_key},
            )
            if r.status_code in (401, 403):
                return CreditStatus(
                    known=True, provider="google",
                    reachable=True, auth_valid=False,
                    error=f"google rejected the key: HTTP {r.status_code} — {r.text[:200]}",
                )
            if r.status_code != 200:
                return CreditStatus(
                    known=False, provider="google",
                    reachable=True,
                    error=f"/v1beta/models HTTP {r.status_code}: {r.text[:200]}",
                )
            return CreditStatus(
                known=True, provider="google",
                reachable=True, auth_valid=True,
                error="auth ok; google does not expose a user-key balance endpoint",
            )
    except Exception as e:  # noqa: BLE001
        return CreditStatus(
            known=False, provider="google",
            reachable=False,
            error=f"google probe raised: {e}",
        )


def _probe_huggingface(api_key: str, timeout_s: float) -> CreditStatus:
    """HuggingFace: ``/api/whoami-v2`` confirms the token belongs to a user."""
    try:
        with httpx.Client(timeout=timeout_s) as c:
            r = c.get(
                "https://huggingface.co/api/whoami-v2",
                headers={"Authorization": f"Bearer {api_key}"},
            )
            if r.status_code in (401, 403):
                return CreditStatus(
                    known=True, provider="huggingface",
                    reachable=True, auth_valid=False,
                    error=f"huggingface rejected the key: HTTP {r.status_code}",
                )
            if r.status_code != 200:
                return CreditStatus(
                    known=False, provider="huggingface",
                    reachable=True,
                    error=f"/api/whoami-v2 HTTP {r.status_code}: {r.text[:200]}",
                )
            return CreditStatus(
                known=True, provider="huggingface",
                reachable=True, auth_valid=True,
                error="auth ok; huggingface does not expose a balance endpoint",
            )
    except Exception as e:  # noqa: BLE001
        return CreditStatus(
            known=False, provider="huggingface",
            reachable=False,
            error=f"huggingface probe raised: {e}",
        )


def _probe_heygen(api_key: str, timeout_s: float) -> CreditStatus:
    """
    HeyGen: ``/v2/user/remaining_quota`` returns ``remaining_quota`` and
    ``details`` containing breakdown. Quota is in HeyGen credits (closest
    USD-mapping is "10 credits ~= $0.10"). Surface as raw quota_remaining.
    """
    try:
        with httpx.Client(timeout=timeout_s) as c:
            r = c.get(
                "https://api.heygen.com/v2/user/remaining_quota",
                headers={"X-Api-Key": api_key},
            )
            if r.status_code in (401, 403):
                return CreditStatus(
                    known=True, provider="heygen",
                    reachable=True, auth_valid=False,
                    error=f"heygen rejected the key: HTTP {r.status_code}",
                )
            if r.status_code != 200:
                return CreditStatus(
                    known=False, provider="heygen",
                    reachable=True,
                    error=f"/v2/user/remaining_quota HTTP {r.status_code}: {r.text[:200]}",
                )
            data = (r.json() or {}).get("data") or r.json() or {}
            remaining = data.get("remaining_quota")
            return CreditStatus(
                known=True, provider="heygen",
                reachable=True, auth_valid=True,
                quota_remaining=int(remaining) if remaining is not None else None,
                quota_unit="credits",
            )
    except Exception as e:  # noqa: BLE001
        return CreditStatus(
            known=False, provider="heygen",
            reachable=False,
            error=f"heygen probe raised: {e}",
        )


# Registry: provider name -> sync probe. Tested probes only; entries that
# would require admin credentials we don't store (org-level usage endpoints)
# are deliberately absent.
_SYNC_PROBES: Dict[str, Callable[[str, float], CreditStatus]] = {
    "openrouter": _probe_openrouter,
    "elevenlabs": _probe_elevenlabs,
    "deepgram": _probe_deepgram,
    "brave": _probe_brave_search,
    "openai": _probe_openai,
    "anthropic": _probe_anthropic,
    "google": _probe_google,
    "gemini": _probe_google,  # Gemini key uses the same Google AI Studio endpoint
    "huggingface": _probe_huggingface,
    "heygen": _probe_heygen,
}


def _resolve_api_key(provider: str, ecosystem_id: Optional[int]) -> Optional[str]:
    """
    Resolve the API key for ``(provider, ecosystem_id)`` via the unified
    credential cascade. ``ecosystem_id=None`` is treated as platform/admin.
    """
    try:
        from modules.database import SessionLocal
        from modules.ecosystem_api_keys import EcosystemAPIKeyManager
        scope = ecosystem_id if ecosystem_id is not None else ADMIN_ECOSYSTEM_ID
        db = SessionLocal()
        try:
            return EcosystemAPIKeyManager.get_api_key(db, scope, provider)
        finally:
            db.close()
    except Exception as e:  # noqa: BLE001
        logger.warning(
            "[CREDITS_SYNC] Failed to resolve %s key for eco=%s: %s",
            provider, ecosystem_id, e,
        )
        return None


def check_provider_balance_sync(
    provider: str,
    ecosystem_id: Optional[int] = None,
    timeout_s: float = 5.0,
) -> CreditStatus:
    """
    Synchronously probe a provider's credential endpoint for the trip /
    integrity / debugging paths.

    Dispatches to a per-provider probe in ``_SYNC_PROBES``. Caches the
    result per ``(provider, ecosystem_id)`` for ``_SYNC_CACHE_TTL`` so a
    burst of "should I trip the circuit?" checks across worker threads
    doesn't hammer the provider.

    Returns ``CreditStatus`` with ``known=False`` (rather than raising) when
    the probe itself can't run — callers should treat ``known=False`` as
    "I can't tell, fall back to legacy behavior."
    """
    cache_key = (provider, ecosystem_id)
    now = datetime.now(timezone.utc)
    cached = _SYNC_CACHE.get(cache_key)
    if cached is not None and (now - cached.checked_at) < _SYNC_CACHE_TTL:
        return cached

    probe = _SYNC_PROBES.get(provider)
    if probe is None:
        status = CreditStatus(
            known=False, provider=provider, ecosystem_id=ecosystem_id,
            error="No sync probe registered for this provider",
        )
        _SYNC_CACHE[cache_key] = status
        return status

    api_key = _resolve_api_key(provider, ecosystem_id)
    if not api_key:
        status = CreditStatus(
            known=False, provider=provider, ecosystem_id=ecosystem_id,
            error="No API key resolved for this provider/ecosystem",
        )
        _SYNC_CACHE[cache_key] = status
        return status

    status = probe(api_key, timeout_s)
    status.ecosystem_id = ecosystem_id
    _SYNC_CACHE[cache_key] = status
    return status


def check_all_provider_credentials_sync(
    ecosystem_id: Optional[int] = None,
    providers: Optional[list] = None,
    timeout_s: float = 5.0,
) -> Dict[str, CreditStatus]:
    """
    Probe every (or a specific subset of) configured provider(s) for the
    given ecosystem and return a ``{provider_name: CreditStatus}`` map.

    Designed for integrity checks and on-demand audits — runs in a single
    sync loop, no event loop required.

    With ``providers=None``, probes every provider in ``_SYNC_PROBES``.
    With ``ecosystem_id=None``, probes the admin/platform credentials.
    """
    targets = providers or list(_SYNC_PROBES.keys())
    out: Dict[str, CreditStatus] = {}
    for p in targets:
        out[p] = check_provider_balance_sync(p, ecosystem_id=ecosystem_id, timeout_s=timeout_s)
    return out


def invalidate_sync_credit_cache(
    provider: Optional[str] = None,
    ecosystem_id: Optional[int] = None,
) -> None:
    """
    Drop the sync probe cache so the next call hits the provider fresh.

    With both args ``None``, drops everything. With a provider but no
    ``ecosystem_id``, drops every cached scope for that provider. With both
    set, drops only that specific ``(provider, ecosystem_id)`` entry.
    """
    if provider is None:
        _SYNC_CACHE.clear()
        return
    if ecosystem_id is None:
        for key in list(_SYNC_CACHE.keys()):
            if key[0] == provider:
                _SYNC_CACHE.pop(key, None)
        return
    _SYNC_CACHE.pop((provider, ecosystem_id), None)


# Back-compat aliases — the codebase started with a credit-balance vocabulary
# even though the data model now covers reachability + non-USD quotas. New
# callers should prefer the ``provider_probe_*`` names.
provider_probe_sync = check_provider_balance_sync
check_all_provider_probes_sync = check_all_provider_credentials_sync
invalidate_sync_probe_cache = invalidate_sync_credit_cache
