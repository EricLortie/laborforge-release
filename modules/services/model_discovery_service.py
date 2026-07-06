"""
Model Discovery Service (LiteLLM-first)

Standardizes model discoverability into:
- ProviderModel (global catalog): pricing, capabilities, limits, provenance
- ProviderModelSnapshot (ecosystem-scoped): availability + last seen/discovered

This service is designed to support caching refactors by:
- providing ecosystem-aware snapshot reads
- updating catalog/snapshots opportunistically on use
- enabling scheduled refresh tasks (via scheduler Task routing)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from modules.models import ProviderModel, ProviderModelSnapshot
from modules.utils import utcnow

logger = logging.getLogger(__name__)


# How fresh do we consider a ProviderModel row before we don't bother
# triggering a discovery refresh on observe-on-use? One week matches the
# operator-facing "is this catalog stale?" expectation (any longer and
# we're shipping last-month's pricing). Shorter than this and we'd
# enqueue too many Celery tasks under load.
CATALOG_STALENESS_THRESHOLD = timedelta(days=7)

# Minimum gap between observe-triggered refresh enqueues for the same
# (ecosystem_id, provider) pair. Without this throttle a hot model could
# enqueue a refresh on every turn (i.e. dozens per minute), which would
# both spam the Celery queue and hammer the upstream provider /models
# endpoint.
OBSERVE_REFRESH_THROTTLE = timedelta(minutes=15)


@dataclass(frozen=True)
class NormalizedModel:
    provider: str
    model_id: str
    model_name: str
    display_name: Optional[str]
    description: Optional[str]
    capabilities: Dict[str, Any]
    pricing: Dict[str, Any]
    limits: Dict[str, Any]
    provenance: Dict[str, Any]


def _litellm_cost_key(provider: str, model_name: str, model_id: Optional[str] = None) -> List[str]:
    """
    Return candidate keys for litellm.model_cost lookups.
    LiteLLM often keys by 'provider/model' but may contain bare names.
    """
    keys: List[str] = []
    if model_id:
        keys.append(model_id)
        if "/" not in model_id:
            keys.append(f"{provider}/{model_id}")
    if model_name:
        keys.append(model_name)
        if "/" not in model_name:
            keys.append(f"{provider}/{model_name}")
    # de-dupe while preserving order
    seen = set()
    out = []
    for k in keys:
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    return out


class ModelDiscoveryService:
    """
    LiteLLM-first, provider-fallback model discovery and persistence.

    Notes:
    - We intentionally do not hardcode model names.
    - Pricing/caps are updated only when we have a source of truth (LiteLLM cost map
      or provider API metadata).
    """

    def __init__(self, db: Session):
        self.db = db

    # ---------------------------------------------------------------------
    # Public read APIs (fast, cache-friendly)
    # ---------------------------------------------------------------------
    def list_models_for_provider(
        self,
        *,
        ecosystem_id: int,
        provider: str,
        include_unavailable: bool = False,
        limit: int = 500,
    ) -> List[Dict[str, Any]]:
        """
        Return an ecosystem-specific view of models for UI consumption.

        Data comes from ProviderModelSnapshot (availability) joined to ProviderModel (catalog).
        """
        q = self.db.query(ProviderModelSnapshot).filter(
            ProviderModelSnapshot.ecosystem_id == ecosystem_id,
            ProviderModelSnapshot.provider == provider,
        )
        if not include_unavailable:
            q = q.filter(ProviderModelSnapshot.is_available == True)  # noqa: E712
        snapshots = q.order_by(ProviderModelSnapshot.model_name.asc().nullslast()).limit(limit).all()

        # If we have no snapshots yet (common right after reset/seed), fall back to the
        # global ProviderModel catalog so the UI can still show "seeded models" without
        # requiring live provider discovery calls (which depend on API keys/network).
        #
        # The returned availability block is marked as catalog-only (no last_seen/discovered).
        if not snapshots:
            q2 = self.db.query(ProviderModel).filter(
                ProviderModel.provider == provider,
                ProviderModel.is_available == True,  # noqa: E712
            )
            catalog_rows = q2.order_by(ProviderModel.model_name.asc().nullslast()).limit(limit).all()
            now = utcnow()
            models: List[Dict[str, Any]] = []
            for row in catalog_rows:
                # Staleness signal for the fallback path. Without this,
                # callers can't tell whether catalog_seed data is 30
                # seconds old or 4 months old — and the YAML seed goes
                # stale within weeks if the dynamic sync isn't running
                # (which is the whole reason this fallback exists). We
                # use ``last_verified`` (set by every sync path) when
                # available, otherwise ``updated_at`` (set by the ORM
                # on any column write).
                last_refreshed = row.last_verified or row.updated_at
                is_stale = (
                    last_refreshed is None
                    or (now - last_refreshed) >= CATALOG_STALENESS_THRESHOLD
                )
                models.append(
                    {
                        "id": row.model_id or f"{row.provider}/{row.model_name}",
                        "name": row.model_name,
                        "display_name": row.display_name or row.model_name,
                        "description": row.description,
                        "type": "llm_model",
                        "capabilities": row.get_capability_list(),
                        "pricing": row.to_dict().get("pricing"),
                        "context_window": row.context_window,
                        "max_output_tokens": row.max_output_tokens,
                        # Lifecycle: clients use these to render
                        # "retiring in N days" warnings and to plan
                        # migrations before sunset_date passes.
                        "is_deprecated": row.is_deprecated,
                        "deprecation_date": row.deprecation_date.isoformat() if row.deprecation_date else None,
                        "sunset_date": row.sunset_date.isoformat() if row.sunset_date else None,
                        "availability": {
                            "is_available": True,
                            "last_seen_at": None,
                            "last_discovered_at": None,
                            "last_refreshed_at": last_refreshed.isoformat() if last_refreshed else None,
                            "is_stale": is_stale,
                            "staleness_threshold_days": CATALOG_STALENESS_THRESHOLD.days,
                            "source": "catalog_seed",
                            "last_error": None,
                        },
                    }
                )
            return models

        models: List[Dict[str, Any]] = []
        for snap in snapshots:
            catalog = self.db.query(ProviderModel).filter(
                ProviderModel.provider == provider,
                ProviderModel.model_name == (snap.model_name or ""),
                ProviderModel.is_available == True,  # noqa: E712
            ).first()

            models.append(
                {
                    "id": snap.model_id,
                    "name": snap.model_name or snap.model_id,
                    "display_name": (catalog.display_name if catalog and catalog.display_name else snap.model_name or snap.model_id),
                    "description": catalog.description if catalog else None,
                    "type": "llm_model",
                    "capabilities": catalog.get_capability_list() if catalog else [],
                    "pricing": (catalog.to_dict().get("pricing") if catalog else {"input_per_1m": None, "output_per_1m": None, "currency": "USD"}),
                    "context_window": catalog.context_window if catalog else None,
                    "max_output_tokens": catalog.max_output_tokens if catalog else None,
                    "is_deprecated": catalog.is_deprecated if catalog else False,
                    "deprecation_date": (
                        catalog.deprecation_date.isoformat()
                        if catalog and catalog.deprecation_date else None
                    ),
                    "sunset_date": (
                        catalog.sunset_date.isoformat()
                        if catalog and catalog.sunset_date else None
                    ),
                    "availability": {
                        "is_available": snap.is_available,
                        "last_seen_at": snap.last_seen_at.isoformat() if snap.last_seen_at else None,
                        "last_discovered_at": snap.last_discovered_at.isoformat() if snap.last_discovered_at else None,
                        "source": snap.source,
                        "last_error": snap.last_error,
                    },
                }
            )
        return models

    # ---------------------------------------------------------------------
    # Lifecycle (deprecation / sunset)
    # ---------------------------------------------------------------------
    def mark_model_lifecycle(
        self,
        *,
        provider: str,
        model_name: str,
        deprecation_date: Optional[datetime] = None,
        sunset_date: Optional[datetime] = None,
        is_deprecated: Optional[bool] = None,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Record a model lifecycle event (deprecation announcement, sunset).

        Provider ``/models`` endpoints don't carry sunset metadata —
        when DeepSeek announces that ``deepseek-chat`` retires on
        2026-07-24, the model is still in the live listing today, so
        the auto-sync path has no way to know. This method is the
        operator/agent-driven entrypoint to record that ahead of time
        so cost reports and the UI can show "retiring in N days"
        warnings and admins can plan migrations.

        All three fields are optional; pass only the ones you want to
        update. Passing ``is_deprecated=True`` is independent of the
        dates — a model can be deprecated immediately (no future
        sunset) or scheduled for sunset (no current deprecation).

        ``reason`` lands in ``extended_metadata["lifecycle_notes"]`` as
        an audit trail. We don't add a new column for it — the
        free-text shape doesn't justify the schema churn.

        Returns the updated state dict (suitable for logging / response).
        """
        row = self.db.query(ProviderModel).filter(
            ProviderModel.provider == provider,
            ProviderModel.model_name == model_name,
        ).first()
        if row is None:
            return {
                "success": False,
                "reason": "model_not_in_catalog",
                "provider": provider,
                "model_name": model_name,
            }

        before_state = {
            "is_deprecated": row.is_deprecated,
            "deprecation_date": row.deprecation_date.isoformat() if row.deprecation_date else None,
            "sunset_date": row.sunset_date.isoformat() if row.sunset_date else None,
        }

        if deprecation_date is not None:
            row.deprecation_date = deprecation_date
        if sunset_date is not None:
            row.sunset_date = sunset_date
        if is_deprecated is not None:
            row.is_deprecated = bool(is_deprecated)

        # If sunset has passed, also flip is_available off — the model
        # cannot be safely routed to after that date even if the
        # /models endpoint still lists it (providers sometimes keep
        # documentation pages live past the actual cutover).
        now = utcnow()
        if row.sunset_date is not None and row.sunset_date <= now:
            row.is_available = False
            row.is_deprecated = True

        if reason:
            meta = dict(row.extended_metadata or {})
            notes = list(meta.get("lifecycle_notes") or [])
            notes.append({
                "at": now.isoformat(),
                "reason": reason,
                "before": before_state,
                "after": {
                    "is_deprecated": row.is_deprecated,
                    "deprecation_date": row.deprecation_date.isoformat() if row.deprecation_date else None,
                    "sunset_date": row.sunset_date.isoformat() if row.sunset_date else None,
                },
            })
            meta["lifecycle_notes"] = notes[-20:]  # cap audit trail to avoid unbounded growth
            row.extended_metadata = meta

        self.db.commit()

        return {
            "success": True,
            "provider": provider,
            "model_name": model_name,
            "before": before_state,
            "after": {
                "is_deprecated": row.is_deprecated,
                "deprecation_date": row.deprecation_date.isoformat() if row.deprecation_date else None,
                "sunset_date": row.sunset_date.isoformat() if row.sunset_date else None,
            },
            "is_available": row.is_available,
        }

    # ---------------------------------------------------------------------
    # Update-on-use (opportunistic)
    # ---------------------------------------------------------------------
    def observe_model_use(
        self,
        *,
        ecosystem_id: int,
        provider: str,
        model_name: str,
        model_id: Optional[str] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        message_id: Optional[int] = None,
        observed_at: Optional[datetime] = None,
        metadata: Optional[Dict[str, Any]] = None,
        emit_timeline: bool = True,
    ) -> None:
        """
        Record that a model was successfully used in an ecosystem and opportunistically
        update catalog pricing/caps if we can.
        """
        ts = observed_at or utcnow()
        model_id_effective = model_id or f"{provider}/{model_name}" if "/" not in model_name else model_name

        # 1) Snapshot upsert
        snap = self.db.query(ProviderModelSnapshot).filter(
            ProviderModelSnapshot.ecosystem_id == ecosystem_id,
            ProviderModelSnapshot.provider == provider,
            ProviderModelSnapshot.model_id == model_id_effective,
        ).first()
        previous_last_seen_at: Optional[datetime] = snap.last_seen_at if snap else None
        if not snap:
            snap = ProviderModelSnapshot(
                ecosystem_id=ecosystem_id,
                provider=provider,
                model_id=model_id_effective,
                model_name=model_name,
                is_available=True,
                source="observed_use",
                last_seen_at=ts,
                last_discovered_at=ts,
                raw_discovery=metadata or {},
            )
            self.db.add(snap)
        else:
            snap.is_available = True
            snap.last_seen_at = ts
            snap.last_error = None
            snap.source = snap.source or "observed_use"
            if metadata:
                snap.extended_metadata = (snap.extended_metadata or {})
                snap.extended_metadata.update(metadata)

        # 2) Catalog opportunistic upsert from LiteLLM pricing map (if available)
        self._upsert_catalog_from_litellm_cost_map(
            provider=provider,
            model_name=model_name,
            model_id=model_id_effective,
            verified_by="observed_use",
        )

        # 2b) Async catalog refresh trigger — "highest-signal moment"
        #
        # Rationale: when an agent successfully calls a provider with a
        # model the catalog has never heard of (or hasn't verified in
        # over a week), the LiteLLM cost map fallback above is rarely
        # enough to fix it. The real fix is to call the provider's own
        # /models endpoint while we still have a fresh handle on the
        # right ecosystem credentials. We can't do that synchronously
        # (it would block the chat turn), so we enqueue a Celery task.
        #
        # The throttle on the snapshot guards against task storms: a hot
        # model on a busy ecosystem would otherwise enqueue refreshes on
        # every turn.
        try:
            self._maybe_trigger_async_refresh(
                ecosystem_id=ecosystem_id,
                provider=provider,
                model_name=model_name,
                snapshot=snap,
            )
        except Exception as e:
            # Non-fatal: a refresh-trigger failure shouldn't break the
            # observe path (which is in the chat request hot path).
            logger.debug("observe_model_use refresh-trigger skipped: %s", str(e))

        # 3) Timeline: emit a high-signal "model_seen" event (throttled to avoid spam)
        #
        # Rationale: observe-on-use can trigger frequently; we want Timeline to stay comprehensible.
        # We emit only when the model is first seen, or when it hasn't been seen recently.
        if emit_timeline:
            try:
                throttle_window = timedelta(hours=6)
                should_emit = (
                    previous_last_seen_at is None
                    or (ts - previous_last_seen_at) >= throttle_window
                )
                if should_emit:
                    from modules.timeline.emitters import emit_model_event

                    emit_model_event(
                        self.db,
                        ecosystem_id=ecosystem_id,
                        agent_id=agent_id,
                        event_type="model_seen",
                        provider=provider,
                        model_name=model_name,
                        model_id=model_id_effective,
                        metadata={
                            "conversation_id": conversation_id,
                            "message_id": message_id,
                            "observed_at": ts.isoformat(),
                            "throttle_window_hours": 6,
                        } | (metadata or {}),
                        status="completed",
                        include_snapshot=False,
                    )
            except Exception as e:
                logger.debug("Timeline emit for model_seen skipped: %s", str(e))

        self.db.commit()

    # ---------------------------------------------------------------------
    # Async refresh trigger (called from observe_model_use)
    # ---------------------------------------------------------------------
    def _maybe_trigger_async_refresh(
        self,
        *,
        ecosystem_id: int,
        provider: str,
        model_name: str,
        snapshot: ProviderModelSnapshot,
    ) -> Optional[str]:
        """Enqueue a single-provider Celery sync if the catalog is stale.

        Conditions to enqueue:

        - The ProviderModel catalog has no row for (provider, model_name),
          OR the row's ``last_verified`` is None or older than
          ``CATALOG_STALENESS_THRESHOLD`` (default 7 days), AND
        - The snapshot's ``last_discovered_at`` is None or older than
          ``OBSERVE_REFRESH_THROTTLE`` (default 15 minutes), so we don't
          enqueue a flood of refreshes for a single hot model.

        Returns the Celery task id if enqueued, or None if conditions
        weren't met (or if Celery isn't available — see notes below).

        Notes on safety:

        - The refresh is run *async* via ``apply_async`` so the request
          hot path never blocks on it.
        - Failures (Celery broker unreachable, etc.) are swallowed by the
          caller. This method only logs at DEBUG level on the
          "decision not to enqueue" path; the actual enqueue uses
          ``.delay`` which raises if the broker is down — but the
          ``except Exception`` at the call site catches it.
        """
        now = utcnow()
        catalog = self.db.query(ProviderModel).filter(
            ProviderModel.provider == provider,
            ProviderModel.model_name == model_name,
        ).first()

        catalog_is_stale = (
            catalog is None
            or catalog.last_verified is None
            or (now - catalog.last_verified) >= CATALOG_STALENESS_THRESHOLD
        )
        if not catalog_is_stale:
            return None

        last_discovered = snapshot.last_discovered_at if snapshot else None
        if last_discovered is not None and (now - last_discovered) < OBSERVE_REFRESH_THROTTLE:
            logger.debug(
                "Skipping async refresh for %s/%s on ecosystem %s: throttle "
                "window (%s) not elapsed since last discovery at %s",
                provider, model_name, ecosystem_id,
                OBSERVE_REFRESH_THROTTLE, last_discovered.isoformat(),
            )
            return None

        # Stamp the snapshot's last_discovered_at NOW so concurrent calls
        # within the throttle window see it as "already enqueued." This
        # prevents a thundering-herd if multiple agents in the same
        # ecosystem call the same unknown model in the same second.
        # (We're already inside the observe_model_use transaction, which
        # will commit shortly.)
        if snapshot is not None:
            snapshot.last_discovered_at = now

        try:
            from modules.tasks.model_sync_tasks import sync_single_provider
        except ImportError:
            logger.debug(
                "sync_single_provider not importable; skipping async refresh"
            )
            return None

        result = sync_single_provider.delay(provider=provider, ecosystem_id=ecosystem_id)
        task_id = getattr(result, "id", None)
        logger.info(
            "Enqueued async catalog refresh for %s/%s on ecosystem %s "
            "(reason=catalog_stale, task_id=%s)",
            provider, model_name, ecosystem_id, task_id,
        )
        return task_id

    # ---------------------------------------------------------------------
    # Discovery / refresh
    # ---------------------------------------------------------------------
    def refresh_snapshots_for_provider(
        self,
        *,
        ecosystem_id: int,
        provider: str,
        discovered_at: Optional[datetime] = None,
        emit_timeline: bool = False,
        triggered_by_agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Discover models for provider (provider API), update snapshots, and opportunistically
        enrich the catalog (capabilities, metadata).
        """
        ts = discovered_at or utcnow()
        discovered_models = self._discover_models_via_provider_client(ecosystem_id=ecosystem_id, provider=provider)

        # Mark all existing snapshots for this provider as unavailable until seen
        existing = self.db.query(ProviderModelSnapshot).filter(
            ProviderModelSnapshot.ecosystem_id == ecosystem_id,
            ProviderModelSnapshot.provider == provider,
        ).all()
        existing_map = {(s.model_id): s for s in existing}
        seen_ids = set()

        upserted = 0
        for nm in discovered_models:
            seen_ids.add(nm.model_id)
            snap = existing_map.get(nm.model_id)
            if not snap:
                snap = ProviderModelSnapshot(
                    ecosystem_id=ecosystem_id,
                    provider=provider,
                    model_id=nm.model_id,
                    model_name=nm.model_name,
                    is_available=True,
                    source=nm.provenance.get("source"),
                    last_discovered_at=ts,
                    raw_discovery=nm.provenance.get("raw"),
                    extended_metadata={"capabilities": nm.capabilities, "limits": nm.limits},
                )
                self.db.add(snap)
            else:
                snap.is_available = True
                snap.model_name = nm.model_name or snap.model_name
                snap.source = nm.provenance.get("source") or snap.source
                snap.last_discovered_at = ts
                snap.last_error = None
                snap.extended_metadata = snap.extended_metadata or {}
                snap.extended_metadata.update({"capabilities": nm.capabilities, "limits": nm.limits})
                snap.raw_discovery = nm.provenance.get("raw") or snap.raw_discovery

            upserted += 1

            # Enrich catalog from provider data and LiteLLM pricing map
            self._upsert_catalog_from_provider_discovery(nm)
            self._upsert_catalog_from_litellm_cost_map(
                provider=provider,
                model_name=nm.model_name,
                model_id=nm.model_id,
                verified_by="provider_discovery",
            )

        # Mark missing as unavailable (but do not delete)
        marked_unavailable = 0
        for s in existing:
            if s.model_id not in seen_ids:
                if s.is_available:
                    s.is_available = False
                    marked_unavailable += 1
                s.last_error = s.last_error or "Not returned in latest discovery"
                s.last_discovered_at = ts

        self.db.commit()
        result = {
            "success": True,
            "provider": provider,
            "ecosystem_id": ecosystem_id,
            "discovered": len(discovered_models),
            "snapshots_upserted": upserted,
            "snapshots_marked_unavailable": marked_unavailable,
            "discovered_at": ts.isoformat(),
        }

        # Timeline emission is opt-in so UI reads (e.g. Settings -> Models) don't spam the timeline.
        if emit_timeline:
            try:
                from modules.timeline.emitters import emit_model_event

                emit_model_event(
                    self.db,
                    ecosystem_id=ecosystem_id,
                    agent_id=triggered_by_agent_id,
                    event_type="model_snapshot_refreshed",
                    provider=provider,
                    model_name=None,
                    model_id=None,
                    summary=f"Discovered {result['discovered']} models; {result['snapshots_marked_unavailable']} marked unavailable",
                    metadata={
                        "discovered": result["discovered"],
                        "snapshots_upserted": result["snapshots_upserted"],
                        "snapshots_marked_unavailable": result["snapshots_marked_unavailable"],
                        "discovered_at": result["discovered_at"],
                        "trigger": "refresh_snapshots_for_provider",
                    },
                    status="completed",
                    include_snapshot=False,
                )
            except Exception as e:
                logger.debug("Timeline emit for model_snapshot_refreshed skipped: %s", str(e))

        return result

    def refresh_catalog_pricing_from_litellm(self) -> Dict[str, Any]:
        """
        Refresh pricing data from LiteLLM's model_cost map into ProviderModel.
        This is a global catalog refresh, not ecosystem-specific.
        """
        try:
            from litellm import model_cost  # type: ignore
        except Exception as e:
            return {"success": False, "error": f"LiteLLM model_cost not available: {e}"}

        updated = 0
        for model_full_name, cost_data in (model_cost or {}).items():
            provider = "openai"
            model_name = model_full_name
            if "/" in model_full_name:
                provider, model_name = model_full_name.split("/", 1)

            self._upsert_catalog_from_litellm_cost_map(
                provider=provider.lower(),
                model_name=model_name,
                model_id=model_full_name,
                verified_by="litellm_refresh",
                litellm_cost_data=cost_data,
            )
            updated += 1

        self.db.commit()
        return {"success": True, "models_touched": updated}

    # ---------------------------------------------------------------------
    # Internals
    # ---------------------------------------------------------------------
    def _discover_models_via_provider_client(self, *, ecosystem_id: int, provider: str) -> List[NormalizedModel]:
        """
        Discover model list via provider-specific client list_models.
        This is the safe fallback even in a LiteLLM-first architecture, because LiteLLM itself
        does not universally provide dynamic model enumeration for all providers.
        """
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.providers.factory import get_provider_client

            # Pass db to avoid connection leaks
            config_manager = CascadingConfigManager(self.db)
            provider_config = config_manager.get_provider_config(ecosystem_id, provider)
            if not provider_config:
                raise ValueError(f"Provider {provider} not configured for ecosystem {ecosystem_id}")

            client = get_provider_client(provider, cfg=provider_config, ecosystem_id=ecosystem_id, use_litellm=False)
            if not hasattr(client, "list_models"):
                return []
            raw_models = client.list_models() or []
        except Exception as e:
            logger.warning("Model discovery failed for provider=%s ecosystem_id=%s: %s", provider, ecosystem_id, str(e))
            return []

        normalized: List[NormalizedModel] = []
        for m in raw_models:
            # Many providers return dicts; normalize lightly
            if isinstance(m, dict):
                m_id = (m.get("model_id") or m.get("id") or m.get("name") or "").strip()
                m_name = (m.get("model_name") or m.get("name") or m_id).strip()
                display = m.get("display_name") or m.get("displayName") or None
                desc = m.get("description") or None
                caps = m.get("capabilities") or {}
                limits = {
                    "context_window": m.get("context_window") or m.get("contextWindow"),
                    "max_output_tokens": m.get("max_output_tokens") or m.get("maxOutputTokens"),
                }
                normalized.append(
                    NormalizedModel(
                        provider=provider,
                        model_id=m_id or f"{provider}/{m_name}",
                        model_name=m_name,
                        display_name=display,
                        description=desc,
                        capabilities=caps if isinstance(caps, dict) else {},
                        pricing=m.get("pricing") if isinstance(m.get("pricing"), dict) else {},
                        limits=limits,
                        provenance={"source": "provider_api", "raw": m, "discovered_at": utcnow().isoformat()},
                    )
                )
            else:
                name = str(m)
                normalized.append(
                    NormalizedModel(
                        provider=provider,
                        model_id=f"{provider}/{name}" if "/" not in name else name,
                        model_name=name.split("/", 1)[1] if "/" in name else name,
                        display_name=None,
                        description=None,
                        capabilities={},
                        pricing={},
                        limits={},
                        provenance={"source": "provider_api", "raw": {"value": name}, "discovered_at": utcnow().isoformat()},
                    )
                )
        return normalized

    def _upsert_catalog_from_provider_discovery(self, nm: NormalizedModel) -> None:
        """
        Upsert ProviderModel with provider-discovered metadata.
        Only sets fields we actually have.
        """
        model = self.db.query(ProviderModel).filter(
            ProviderModel.provider == nm.provider,
            ProviderModel.model_name == nm.model_name,
        ).first()

        if not model:
            # Concurrency-safe-ish insert: protect against duplicate inserts from parallel discovery/refresh paths.
            # We use a nested transaction to avoid poisoning the outer transaction if the unique constraint fires.
            try:
                with self.db.begin_nested():
                    model = ProviderModel(
                        provider=nm.provider,
                        model_name=nm.model_name,
                        model_id=nm.model_id,
                        display_name=nm.display_name,
                        description=nm.description,
                        data_source="provider_api",
                        last_verified=utcnow(),
                        verified_by="provider_discovery",
                        is_available=True,
                        raw_api_response=nm.provenance.get("raw"),
                        # Default to True for modern models (2025+)
                        supports_function_calling=True,
                    )
                    self.db.add(model)
                    self.db.flush()
            except IntegrityError:
                # Someone else inserted the row; re-load and continue with updates below.
                self.db.rollback()
                model = self.db.query(ProviderModel).filter(
                    ProviderModel.provider == nm.provider,
                    ProviderModel.model_name == nm.model_name,
                ).first()
        else:
            # Refresh core identity fields (safe updates)
            model.model_id = model.model_id or nm.model_id
            model.display_name = nm.display_name or model.display_name
            model.description = nm.description or model.description
            model.raw_api_response = nm.provenance.get("raw") or model.raw_api_response
            model.last_verified = utcnow()
            model.verified_by = "provider_discovery"
            model.data_source = model.data_source or "provider_api"

        # Capability normalization (best-effort)
        caps = nm.capabilities or {}
        if isinstance(caps, dict):
            # Only update when explicitly provided
            if "supports_function_calling" in caps:
                model.supports_function_calling = bool(caps.get("supports_function_calling"))
            if "supports_vision" in caps:
                model.supports_vision = bool(caps.get("supports_vision"))
            if "supports_streaming" in caps:
                model.supports_streaming = bool(caps.get("supports_streaming"))

        # Limits (best-effort)
        if nm.limits:
            if nm.limits.get("context_window") is not None:
                try:
                    model.context_window = int(nm.limits["context_window"])
                except Exception:
                    pass
            if nm.limits.get("max_output_tokens") is not None:
                try:
                    model.max_output_tokens = int(nm.limits["max_output_tokens"])
                except Exception:
                    pass

        # Pricing extraction from provider discovery (e.g., OpenRouter, Vertex AI)
        # This is the PRIMARY source for providers that expose pricing via API.
        # Falls back to LiteLLM pricing map only if provider doesn't supply pricing.
        if nm.pricing and isinstance(nm.pricing, dict):
            input_price, output_price = self._normalize_provider_pricing(nm.pricing, nm.provider)
            if input_price is not None:
                model.input_price_per_1m_tokens = input_price
                model.input_price_per_1k_tokens = input_price / 1000.0
            if output_price is not None:
                model.output_price_per_1m_tokens = output_price
                model.output_price_per_1k_tokens = output_price / 1000.0
            if input_price is not None or output_price is not None:
                model.data_source = "provider_api"
                logger.debug(
                    "Extracted pricing from provider API for %s/%s: input=$%.6f/1M, output=$%.6f/1M",
                    nm.provider, nm.model_name,
                    input_price or 0, output_price or 0
                )

    def _normalize_provider_pricing(
        self,
        pricing: Dict[str, Any],
        provider: str,
    ) -> Tuple[Optional[float], Optional[float]]:
        """
        Normalize pricing from various provider formats to per-1M-tokens USD.

        Supported formats:
        - OpenRouter: {"prompt": "0.0000001", "completion": "0.0000004"} (per-token, strings)
        - Standard: {"input_cost_per_token": 0.0001, "output_cost_per_token": 0.0002}
        - Per-1K: {"input_per_1k": 0.001, "output_per_1k": 0.002}
        - Per-1M: {"input_per_1m": 1.0, "output_per_1m": 2.0}

        Returns:
            Tuple of (input_price_per_1m, output_price_per_1m) in USD, or None if not available.
        """
        input_price: Optional[float] = None
        output_price: Optional[float] = None

        try:
            # OpenRouter format: prompt/completion as strings, per-token
            # Note: Some providers use -1 as sentinel for "no pricing available"
            if "prompt" in pricing or "completion" in pricing:
                prompt_val = pricing.get("prompt")
                completion_val = pricing.get("completion")
                if prompt_val is not None:
                    pv = float(prompt_val)
                    if pv >= 0:  # Skip negative sentinel values
                        input_price = pv * 1_000_000  # per-token to per-1M
                if completion_val is not None:
                    cv = float(completion_val)
                    if cv >= 0:  # Skip negative sentinel values
                        output_price = cv * 1_000_000

            # Standard per-token format (numeric)
            elif "input_cost_per_token" in pricing or "output_cost_per_token" in pricing:
                if pricing.get("input_cost_per_token") is not None:
                    input_price = float(pricing["input_cost_per_token"]) * 1_000_000
                if pricing.get("output_cost_per_token") is not None:
                    output_price = float(pricing["output_cost_per_token"]) * 1_000_000

            # Per-1K format
            elif "input_per_1k" in pricing or "output_per_1k" in pricing:
                if pricing.get("input_per_1k") is not None:
                    input_price = float(pricing["input_per_1k"]) * 1000  # per-1K to per-1M
                if pricing.get("output_per_1k") is not None:
                    output_price = float(pricing["output_per_1k"]) * 1000

            # Per-1M format (already normalized)
            elif "input_per_1m" in pricing or "output_per_1m" in pricing:
                if pricing.get("input_per_1m") is not None:
                    input_price = float(pricing["input_per_1m"])
                if pricing.get("output_per_1m") is not None:
                    output_price = float(pricing["output_per_1m"])

            # Anthropic/Google format variations
            elif "input_price" in pricing or "output_price" in pricing:
                # Assume per-1M if values are > 0.01 (unlikely per-token)
                if pricing.get("input_price") is not None:
                    val = float(pricing["input_price"])
                    input_price = val if val > 0.01 else val * 1_000_000
                if pricing.get("output_price") is not None:
                    val = float(pricing["output_price"])
                    output_price = val if val > 0.01 else val * 1_000_000

        except (ValueError, TypeError) as e:
            logger.warning("Failed to parse pricing for provider %s: %s (pricing=%s)", provider, e, pricing)
            return None, None

        return input_price, output_price

    def _upsert_catalog_from_litellm_cost_map(
        self,
        *,
        provider: str,
        model_name: str,
        model_id: str,
        verified_by: str,
        litellm_cost_data: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Update ProviderModel pricing/caps/limits from LiteLLM's pricing database, if available.
        """
        try:
            from litellm import model_cost  # type: ignore
        except Exception:
            return

        cost_data = litellm_cost_data
        if cost_data is None:
            for k in _litellm_cost_key(provider, model_name, model_id):
                if k in model_cost:
                    cost_data = model_cost.get(k)
                    break

        if not cost_data:
            return

        model = self.db.query(ProviderModel).filter(
            ProviderModel.provider == provider,
            ProviderModel.model_name == model_name,
        ).first()

        if not model:
            try:
                with self.db.begin_nested():
                    model = ProviderModel(
                        provider=provider,
                        model_name=model_name,
                        model_id=model_id,
                        data_source="litellm",
                        last_verified=utcnow(),
                        verified_by=verified_by,
                        is_available=True,
                        raw_api_response=cost_data,
                        confidence_score=0.85,
                        # Default to True for modern models (2025+)
                        supports_function_calling=True,
                    )
                    self.db.add(model)
                    self.db.flush()
            except IntegrityError:
                self.db.rollback()
                model = self.db.query(ProviderModel).filter(
                    ProviderModel.provider == provider,
                    ProviderModel.model_name == model_name,
                ).first()
        else:
            model.last_verified = utcnow()
            model.verified_by = verified_by
            model.raw_api_response = cost_data

        # Pricing extraction (LiteLLM uses per-token)
        in_cost = cost_data.get("input_cost_per_token")
        out_cost = cost_data.get("output_cost_per_token")
        if in_cost is not None:
            try:
                model.input_price_per_1m_tokens = float(in_cost) * 1_000_000
                model.input_price_per_1k_tokens = float(in_cost) * 1_000
            except Exception:
                pass
        if out_cost is not None:
            try:
                model.output_price_per_1m_tokens = float(out_cost) * 1_000_000
                model.output_price_per_1k_tokens = float(out_cost) * 1_000
            except Exception:
                pass

        # Limits
        for key, target_attr in [
            ("max_tokens", "context_window"),
            ("max_input_tokens", "max_input_tokens"),
            ("max_output_tokens", "max_output_tokens"),
        ]:
            v = cost_data.get(key)
            if v is not None:
                try:
                    setattr(model, target_attr, int(float(v)))
                except Exception:
                    pass

        # Capabilities
        if isinstance(cost_data.get("supports_function_calling"), bool):
            model.supports_function_calling = bool(cost_data.get("supports_function_calling"))
        if isinstance(cost_data.get("supports_vision"), bool):
            model.supports_vision = bool(cost_data.get("supports_vision"))


def get_model_discovery_service(db: Session) -> ModelDiscoveryService:
    return ModelDiscoveryService(db)


