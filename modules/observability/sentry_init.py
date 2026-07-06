"""Optional, DSN-gated Sentry initialization.

Sentry ships as a dependency (``sentry-sdk`` in pyproject/requirements) but is an
*opt-in* error aggregator: it only activates when ``SENTRY_DSN`` is set in the
environment. A local / self-hosted ``$0`` stack with no DSN pays nothing —
``init_sentry()`` is a no-op and **no data leaves the box**. Operators who run a
self-hosted Sentry / GlitchTip simply export ``SENTRY_DSN`` (and optionally
``SENTRY_TRACES_SAMPLE_RATE``) and both the API and Celery workers start
reporting unhandled exceptions.

This is deliberately *additive* to the always-on, DB-backed error funnel
(``DatabaseHandler`` -> ``log_entries``, ``EventBusErrorHandler`` -> the
``/monitoring`` websocket). Sentry does not replace that funnel; it augments it
with grouping/alerting for operators who want an external aggregator. See
docs/development/MONITORING.md.
"""
from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

_initialized = False


def _float_env(name: str, default: float) -> float:
    try:
        raw = os.getenv(name)
        return float(raw) if raw not in (None, "") else default
    except (TypeError, ValueError):
        return default


def init_sentry(component: str) -> bool:
    """Initialize Sentry iff ``SENTRY_DSN`` is set. Returns True if activated.

    ``component`` is a short process tag ("api" | "celery" | ...) recorded as a
    Sentry tag so events can be filtered by process. Safe to call more than
    once; only the first DSN-backed call initializes. Never raises — a
    misconfiguration degrades to "no Sentry", never to a crashed process.
    """
    global _initialized
    if _initialized:
        return True

    dsn = (os.getenv("SENTRY_DSN") or "").strip()
    if not dsn:
        return False

    try:
        import sentry_sdk
    except Exception as exc:  # pragma: no cover - dependency is declared
        logger.warning("SENTRY_DSN is set but sentry_sdk could not be imported: %s", exc)
        return False

    integrations = []

    # ERROR+ log records become Sentry events; INFO+ become breadcrumbs. This
    # rides the SAME root-logger funnel already in place, so anything that today
    # reaches log_entries also reaches Sentry when a DSN is configured.
    try:
        from sentry_sdk.integrations.logging import LoggingIntegration

        event_level = logging.getLevelName(
            (os.getenv("SENTRY_LOG_EVENT_LEVEL") or "ERROR").upper()
        )
        if not isinstance(event_level, int):
            event_level = logging.ERROR
        integrations.append(
            LoggingIntegration(level=logging.INFO, event_level=event_level)
        )
    except Exception:  # pragma: no cover
        pass

    if component == "api":
        for path, name in (
            ("sentry_sdk.integrations.starlette", "StarletteIntegration"),
            ("sentry_sdk.integrations.fastapi", "FastApiIntegration"),
        ):
            try:
                mod = __import__(path, fromlist=[name])
                integrations.append(getattr(mod, name)())
            except Exception:  # pragma: no cover
                pass
    elif component == "celery":
        try:
            from sentry_sdk.integrations.celery import CeleryIntegration

            integrations.append(CeleryIntegration())
        except Exception:  # pragma: no cover
            pass

    try:
        sentry_sdk.init(
            dsn=dsn,
            environment=os.getenv("ENVIRONMENT", "development"),
            release=(os.getenv("LABORFORGE_RELEASE") or os.getenv("GIT_SHA") or None),
            # Tracing/profiling default OFF (0.0) so a DSN alone does not silently
            # start sampling spans; operators opt in via the sample-rate env vars.
            traces_sample_rate=_float_env("SENTRY_TRACES_SAMPLE_RATE", 0.0),
            profiles_sample_rate=_float_env("SENTRY_PROFILES_SAMPLE_RATE", 0.0),
            # Do not ship PII (usernames, cookies, request bodies) by default.
            send_default_pii=False,
            integrations=integrations,
        )
        try:
            sentry_sdk.set_tag("component", component)
        except Exception:  # pragma: no cover
            pass
        _initialized = True
        logger.info(
            "Sentry initialized for component=%s (environment=%s)",
            component,
            os.getenv("ENVIRONMENT", "development"),
        )
        return True
    except Exception as exc:  # pragma: no cover
        logger.warning("Sentry init failed (continuing without it): %s", exc)
        return False
