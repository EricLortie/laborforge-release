"""GutcheckService — run a curated panel of instincts against one target.

A **gutcheck** is an on-demand reflex battery: it takes one target (an agent's
output, a draft, a decision, a policy) and runs a *selected set* of Instincts
(the constrained reflex agents — see ``modules/services/instinct_service.py``)
against it, returning a panel of verdicts.

This is a thin, secure orchestrator over the existing per-instinct rail. It does
**not** introduce a new agent class, and it is **not** an automatic per-turn
hook. Agents invoke it deliberately and pick the instincts (explicit slugs or a
named profile).

Design (see ``docs/architecture/INSTINCT_GUTCHECK.md``):

1. **Availability** is tenant-scoped. The instincts a caller ecosystem ``E`` can
   use are the reflex instincts that are either platform/system agents (which
   cascade to all ecosystems) or owned by ``E`` itself. An agent in ecosystem A
   can never select or run a tenant instinct owned by ecosystem B.
2. **Selection** = explicit ``instincts`` ∩ available, or a ``profile``'s slugs
   ∩ available, or the ecosystem's default profile. Anything requested but not
   available is reported as ``skipped`` (never silently executed).
3. **Cost** is attributed to and gated on the **caller** ecosystem
   (``invoke_instinct(..., billing_ecosystem_id=E)``), not the instinct's
   platform home.
4. **Caching** keys on ``(caller_ecosystem_id, slug, instinct_version,
   input_hash)`` so re-running a gutcheck on unchanged input is free. Fail-soft:
   when Redis is unavailable, every instinct simply runs.
5. Profiles and caps are **config**, seeded with authoritative defaults
   (``imports/packages/platform/system/gutcheck_profiles.yaml``) and overridable
   per-ecosystem via cascading config.

The service never raises into the caller for a single instinct's failure — those
come back as ``ok=False`` verdicts inside the panel.
"""

from __future__ import annotations

import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from sqlalchemy.orm import Session

from modules.services.instinct_service import (
    get_instinct_spec,
    instinct_reflex_kind,
    is_instinct,
)

logger = logging.getLogger(__name__)

# The Admin Agent is the one platform agent that does NOT cascade to tenants.
# It is not a reflex instinct, so it is excluded by ``is_instinct`` already, but
# we guard the slug explicitly so the rule stays legible and robust.
ADMIN_AGENT_SLUG = "admin"

# Authoritative seed-time defaults for profiles + knobs. This file IS the
# default source (so there are no invented numeric defaults in code); runtime
# overrides come from cascading config. The first existing candidate wins.
GUTCHECK_PROFILES_YAML_CANDIDATES = (
    Path("imports/packages/platform/system/gutcheck_profiles.yaml"),
    Path("imports/system/gutcheck_profiles.yaml"),
)

# Cascading-config setting keys (must be present in SETTINGS_TO_SYNC).
SETTING_PROFILES = "gutcheck_profiles"
SETTING_DEFAULT_PROFILE = "gutcheck_default_profile"
SETTING_MAX_INSTINCTS = "gutcheck_max_instincts"
SETTING_CACHE_TTL = "gutcheck_cache_ttl_seconds"

# Bound the panel fan-out regardless of config, so a misconfiguration can't
# spawn an unbounded thread pool. Selection caps (config) apply on top of this.
_MAX_PARALLELISM = 8


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass
class GutcheckResult:
    """The panel returned by a gutcheck run."""

    verdicts: List[Dict[str, Any]] = field(default_factory=list)
    ran: int = 0           # instincts actually invoked (cache miss)
    cached: int = 0        # verdicts served from cache
    skipped: List[Dict[str, Any]] = field(default_factory=list)  # {slug, reason}
    profile: Optional[str] = None     # the profile used, if any
    selected: List[str] = field(default_factory=list)
    available_count: int = 0
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verdicts": self.verdicts,
            "ran": self.ran,
            "cached": self.cached,
            "skipped": self.skipped,
            "profile": self.profile,
            "selected": self.selected,
            "available_count": self.available_count,
            "error": self.error,
        }


# ---------------------------------------------------------------------------
# Bundled-config loading
# ---------------------------------------------------------------------------


def _load_bundled_config() -> Dict[str, Any]:
    """Load the seed-time gutcheck config (profiles + knobs), or {} on failure."""
    for candidate in GUTCHECK_PROFILES_YAML_CANDIDATES:
        try:
            if not candidate.exists():
                continue
            with open(candidate, "r", encoding="utf-8") as handle:
                data = yaml.safe_load(handle) or {}
            if isinstance(data, dict):
                return data
        except (yaml.YAMLError, OSError) as exc:
            logger.warning("[GUTCHECK] failed to read %s: %s", candidate, exc)
    return {}


def _coerce_profiles(raw: Any) -> Dict[str, List[str]]:
    """Normalise a profiles map to ``{name: [slug, ...]}``, dropping junk."""
    out: Dict[str, List[str]] = {}
    if not isinstance(raw, dict):
        return out
    for name, slugs in raw.items():
        if not isinstance(name, str):
            continue
        if isinstance(slugs, list):
            cleaned = [str(s).strip() for s in slugs if str(s).strip()]
            if cleaned:
                out[name] = cleaned
    return out


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class GutcheckService:
    """Resolve and run gutcheck panels for a caller ecosystem."""

    def __init__(self, db: Session, ecosystem_id: int):
        if ecosystem_id is None:
            # Fail-closed: a gutcheck with no tenant context sees nothing.
            raise ValueError("GutcheckService requires a caller ecosystem_id")
        self.db = db
        self.ecosystem_id = int(ecosystem_id)
        self._bundled = _load_bundled_config()

    # -- config resolution --------------------------------------------------

    def _get_setting(self, key: str, default: Any = None) -> Any:
        try:
            from modules.cascading_config import CascadingConfigManager

            return CascadingConfigManager(self.db).get_setting(
                self.ecosystem_id, key, default=default
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("[GUTCHECK] setting %s lookup failed: %s", key, exc)
            return default

    def resolve_profiles(self) -> Dict[str, List[str]]:
        """Bundled profiles merged (per-key) with any cascading override."""
        profiles = _coerce_profiles(self._bundled.get("profiles"))
        override = self._get_setting(SETTING_PROFILES, default=None)
        if override is not None:
            profiles = {**profiles, **_coerce_profiles(override)}
        return profiles

    def resolve_default_profile(self) -> Optional[str]:
        override = self._get_setting(SETTING_DEFAULT_PROFILE, default=None)
        if isinstance(override, str) and override.strip():
            return override.strip()
        bundled = self._bundled.get("default_profile")
        return bundled.strip() if isinstance(bundled, str) and bundled.strip() else None

    def resolve_max_instincts(self) -> Optional[int]:
        """Per-call cap; ``None`` = no cap. Override wins over bundled."""
        for source in (self._get_setting(SETTING_MAX_INSTINCTS, default=None),
                       self._bundled.get("max_instincts")):
            if source is None:
                continue
            try:
                value = int(source)
                return value if value > 0 else None
            except (TypeError, ValueError):
                continue
        return None

    def resolve_cache_ttl(self) -> Optional[int]:
        """Result-cache TTL in seconds; ``None``/<=0 disables caching."""
        for source in (self._get_setting(SETTING_CACHE_TTL, default=None),
                       self._bundled.get("cache_ttl_seconds")):
            if source is None:
                continue
            try:
                value = int(source)
                return value if value > 0 else None
            except (TypeError, ValueError):
                continue
        return None

    # -- availability (tenant-scoped) --------------------------------------

    @staticmethod
    def is_available_to(agent: Any, ecosystem_id: int) -> bool:
        """Authoritative, pure availability predicate for one agent.

        An agent is gutcheck-available to ``ecosystem_id`` iff it is:
        enabled, NOT the Admin Agent, a reflex instinct, AND either a
        platform/system agent (which cascades to all ecosystems) or owned by
        this ecosystem. This is the security boundary: ecosystem A can never
        see ecosystem B's tenant instincts.
        """
        if not getattr(agent, "enabled", True):
            return False
        if getattr(agent, "slug", None) == ADMIN_AGENT_SLUG:
            return False
        if not is_instinct(agent):
            return False
        if instinct_reflex_kind(agent) is None:
            return False
        return bool(getattr(agent, "is_platform_agent", False)) or (
            getattr(agent, "ecosystem_id", None) == ecosystem_id
        )

    def available_instincts(self) -> List[Any]:
        """Reflex instincts this ecosystem may use.

        The DB query is a coarse prefetch (enabled + platform-or-own-eco); the
        authoritative filter is the pure :meth:`is_available_to` predicate, so
        the isolation rule lives in one testable place.
        """
        from sqlalchemy import or_

        from modules.models import Agent

        rows = (
            self.db.query(Agent)
            .filter(
                Agent.enabled == True,  # noqa: E712
                or_(
                    Agent.is_platform_agent == True,  # noqa: E712
                    Agent.ecosystem_id == self.ecosystem_id,
                ),
            )
            .all()
        )
        return [a for a in rows if self.is_available_to(a, self.ecosystem_id)]

    def list_available(self) -> Dict[str, Any]:
        """Discovery payload: instincts + profiles available to this ecosystem."""
        instincts = self.available_instincts()
        return {
            "instincts": [
                {
                    "slug": a.slug,
                    "kind": instinct_reflex_kind(a),
                    "description": (get_instinct_spec(a).get("description")
                                    or a.persona or a.name),
                }
                for a in instincts
            ],
            "profiles": sorted(self.resolve_profiles().keys()),
            "default_profile": self.resolve_default_profile(),
        }

    # -- selection ----------------------------------------------------------

    def resolve_selection(
        self,
        *,
        available_slugs: List[str],
        instincts: Optional[List[str]] = None,
        profile: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Resolve the set of instinct slugs to run.

        Returns ``{selected, skipped, profile, error}``. ``selected`` is ordered
        and de-duplicated; ``skipped`` records every requested slug that was not
        runnable, with a reason. A truly empty/invalid request yields an
        ``error`` and no selection.
        """
        avail = set(available_slugs)
        skipped: List[Dict[str, Any]] = []
        used_profile: Optional[str] = None

        if instincts:
            requested = list(dict.fromkeys(s.strip() for s in instincts if s and s.strip()))
            source = "explicit"
        else:
            profiles = self.resolve_profiles()
            used_profile = profile or self.resolve_default_profile()
            if not used_profile:
                return {"selected": [], "skipped": [], "profile": None,
                        "error": "no_profile_or_instincts"}
            if used_profile not in profiles:
                return {"selected": [], "skipped": [], "profile": used_profile,
                        "error": f"unknown_profile:{used_profile}"}
            requested = list(dict.fromkeys(profiles[used_profile]))
            source = "profile"

        selected: List[str] = []
        for slug in requested:
            if slug in avail:
                selected.append(slug)
            else:
                skipped.append({"slug": slug, "reason": "not_available"})

        # Apply the per-call cap (config), recording the overflow as skipped.
        cap = self.resolve_max_instincts()
        if cap is not None and len(selected) > cap:
            for slug in selected[cap:]:
                skipped.append({"slug": slug, "reason": "over_max_instincts"})
            selected = selected[:cap]

        error = None
        if not selected and source == "explicit":
            error = "no_available_instincts_selected"
        return {"selected": selected, "skipped": skipped,
                "profile": used_profile, "error": error}

    # -- caching ------------------------------------------------------------

    @staticmethod
    def _input_hash(typed_input: Dict[str, Any], tier: Optional[str]) -> str:
        payload = {"input": typed_input, "tier": tier}
        blob = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]

    def _cache_key(self, agent: Any, input_hash: str) -> str:
        from modules.cache_manager import cache_manager

        version_token = ""
        updated = getattr(agent, "updated_at", None)
        if updated is not None:
            version_token = updated.isoformat() if hasattr(updated, "isoformat") else str(updated)
        return cache_manager.build_key(
            "gutcheck", "v1", "eco", str(self.ecosystem_id),
            agent.slug, version_token, input_hash,
        )

    # -- run ----------------------------------------------------------------

    def run(
        self,
        *,
        target: Any,
        instincts: Optional[List[str]] = None,
        profile: Optional[str] = None,
        tier: Optional[str] = None,
        caller_agent_id: Optional[int] = None,
        caller_conversation_id: Optional[int] = None,
    ) -> GutcheckResult:
        """Run the gutcheck panel and return verdicts.

        ``target`` may be a dict (passed through as the instinct's typed input)
        or any scalar (wrapped as ``{"content": target}``). The same target is
        fed to every selected instinct. Note: the ``router`` instinct needs a
        ``labels`` list inside ``target`` — without it that one verdict fails
        gracefully (reported in the panel), the rest still run.
        """
        typed_input: Dict[str, Any] = (
            dict(target) if isinstance(target, dict) else {"content": target}
        )

        available = self.available_instincts()
        by_slug = {a.slug: a for a in available}
        result = GutcheckResult(available_count=len(available))

        sel = self.resolve_selection(
            available_slugs=list(by_slug.keys()),
            instincts=instincts,
            profile=profile,
        )
        result.skipped = sel["skipped"]
        result.profile = sel["profile"]
        result.selected = sel["selected"]
        if sel["error"]:
            result.error = sel["error"]
            return result
        if not sel["selected"]:
            result.error = "empty_selection"
            return result

        input_hash = self._input_hash(typed_input, tier)
        from modules.cache_manager import cache_manager

        cache_ttl = self.resolve_cache_ttl()

        # Phase 1: cache lookup (cheap, on the calling thread).
        to_run: List[str] = []
        verdicts_by_slug: Dict[str, Dict[str, Any]] = {}
        for slug in sel["selected"]:
            agent = by_slug[slug]
            if cache_ttl:
                cached = cache_manager.get_json(self._cache_key(agent, input_hash))
                if cached is not None:
                    cached["cached"] = True
                    verdicts_by_slug[slug] = cached
                    result.cached += 1
                    continue
            to_run.append(slug)

        # Phase 2: run the cache-miss instincts in parallel, each with its own
        # session (the invoke makes a blocking LLM round-trip).
        if to_run:
            fresh = self._run_parallel(
                to_run,
                typed_input=typed_input,
                tier=tier,
                caller_agent_id=caller_agent_id,
                caller_conversation_id=caller_conversation_id,
            )
            for slug, verdict in fresh.items():
                verdict["cached"] = False
                verdicts_by_slug[slug] = verdict
                result.ran += 1
                if cache_ttl and verdict.get("ok"):
                    cache_manager.set_json(
                        self._cache_key(by_slug[slug], input_hash),
                        {k: v for k, v in verdict.items() if k != "cached"},
                        ttl=cache_ttl,
                    )

        # Preserve selection order.
        result.verdicts = [verdicts_by_slug[s] for s in sel["selected"] if s in verdicts_by_slug]
        self._emit_event(result, caller_agent_id)
        return result

    def _run_parallel(
        self,
        slugs: List[str],
        *,
        typed_input: Dict[str, Any],
        tier: Optional[str],
        caller_agent_id: Optional[int],
        caller_conversation_id: Optional[int],
    ) -> Dict[str, Dict[str, Any]]:
        billing_eco = self.ecosystem_id

        def _one(slug: str) -> Dict[str, Any]:
            from modules.database import SessionLocal
            from modules.services.instinct_service import invoke_instinct

            session = SessionLocal()
            try:
                res = invoke_instinct(
                    session,
                    slug,
                    typed_input,
                    caller_agent_id=caller_agent_id,
                    caller_conversation_id=caller_conversation_id,
                    tier=tier,
                    billing_ecosystem_id=billing_eco,
                )
                return res.to_dict()
            except Exception as exc:  # never let one instinct break the panel
                logger.warning("[GUTCHECK] instinct %s failed: %s", slug, exc)
                return {"ok": False, "slug": slug, "kind": None,
                        "error": f"invocation_failed: {exc}"}
            finally:
                session.close()

        workers = max(1, min(_MAX_PARALLELISM, len(slugs)))
        out: Dict[str, Dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for slug, verdict in zip(slugs, pool.map(_one, slugs)):
                out[slug] = verdict
        return out

    def _emit_event(self, result: GutcheckResult, caller_agent_id: Optional[int]) -> None:
        try:
            from modules.timeline.emitters import emit_agent_event

            if caller_agent_id is None:
                return
            emit_agent_event(
                agent_id=caller_agent_id,
                event_type="gutcheck_invoked",
                data={
                    "ecosystem_id": self.ecosystem_id,
                    "profile": result.profile,
                    "selected": result.selected,
                    "ran": result.ran,
                    "cached": result.cached,
                    "skipped": result.skipped,
                    "ok_count": sum(1 for v in result.verdicts if v.get("ok")),
                },
                db=self.db,
            )
        except Exception as exc:  # never let audit failure break a gutcheck
            logger.debug("[GUTCHECK] event emit failed: %s", exc)
