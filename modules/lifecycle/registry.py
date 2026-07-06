"""Save-time validator registry.

The ``@validates_save`` decorator registers a callable as a validator
for one model class. The dispatcher walks the registry during
SQLAlchemy ``before_flush`` to gate every save path uniformly.

Why a registry rather than per-API hooks
----------------------------------------
Today there are at least five places an Agent can be written:
- ``modules/api/agents.py:create_agent`` (HTTP API)
- ``modules/services/agent_package_service.py:_create_or_update_agent``
  (YAML package install)
- Federation import (cross-instance clone)
- Internal agent factories (system-agent bootstrap)
- Future: agent-self-modification once we wire that up

Asking each caller to remember to call the validator is a strategy that
has demonstrably failed (per the inclusionai/ling-2.6-flash audit).
The registry + ``before_flush`` dispatcher means **every** path
flows through the same gate without each caller having to opt in.

Lifecycle
---------
Registry is process-local; registrations happen at import time. The
dispatcher imports validators from ``modules.lifecycle.validators.*``
to guarantee load order.

Tests can call ``clear_registry()`` to isolate registry state.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Callable, Dict, List, Tuple, Type

from sqlalchemy.orm import Session

from modules.lifecycle.results import ValidationResult

logger = logging.getLogger(__name__)


# Validator signature: takes the model instance + session, returns a result.
SaveTimeValidator = Callable[[object, Session], ValidationResult]

# A single registration: (which events it fires on, the callable).
_REGISTRATION = Tuple[Tuple[str, ...], SaveTimeValidator]

# Registry: model_class -> list of registrations.
_REGISTRY: Dict[Type, List[_REGISTRATION]] = defaultdict(list)


def validates_save(
    model_cls: Type,
    *,
    on: Tuple[str, ...] = ("insert", "update"),
) -> Callable[[SaveTimeValidator], SaveTimeValidator]:
    """Register ``fn`` as a save-time validator for ``model_cls``.

    Parameters
    ----------
    model_cls
        The SQLAlchemy model class to validate. The dispatcher matches
        on ``isinstance(instance, model_cls)`` so subclasses are covered.
    on
        Which flush events to fire on. Default ``("insert", "update")``.
        Pass ``("insert",)`` for create-only validators (e.g. uniqueness
        checks that don't apply on update of the same row).

    Returns
    -------
    The original ``fn`` unchanged. The decorator only registers — it
    doesn't wrap behaviour.

    Example
    -------
    ::

        from modules.lifecycle import validates_save, ValidationResult
        from modules.models import Agent

        @validates_save(Agent, on=("insert", "update"))
        def _validate_agent_model_id(agent, session) -> ValidationResult:
            if not agent.provider or not agent.model:
                return ValidationResult.ok()
            # ...check ProviderModelSnapshot...
            return ValidationResult.ok()
    """
    valid_events = {"insert", "update"}
    bad = set(on) - valid_events
    if bad:
        raise ValueError(
            f"validates_save: unknown event(s) {sorted(bad)}; "
            f"valid options are {sorted(valid_events)}"
        )
    if not on:
        raise ValueError("validates_save: at least one event must be specified")

    def decorator(fn: SaveTimeValidator) -> SaveTimeValidator:
        _REGISTRY[model_cls].append((tuple(on), fn))
        logger.debug(
            "lifecycle: registered save-time validator %s for %s on=%s",
            getattr(fn, "__qualname__", repr(fn)),
            model_cls.__name__,
            on,
        )
        return fn

    return decorator


def registered_validators(
    instance: object, event: str
) -> List[SaveTimeValidator]:
    """Return validators registered for the given instance + event.

    Used by the dispatcher. Matches on ``isinstance(instance, cls)`` so
    a validator on a base class fires for subclasses too.
    """
    if event not in ("insert", "update"):
        return []

    matched: List[SaveTimeValidator] = []
    for model_cls, registrations in _REGISTRY.items():
        if not isinstance(instance, model_cls):
            continue
        for events, fn in registrations:
            if event in events:
                matched.append(fn)
    return matched


def clear_registry() -> None:
    """Wipe the registry. Tests only — never call from app code.

    Production assumes registrations are stable for the process
    lifetime; clearing in flight would silently disable validation.
    """
    _REGISTRY.clear()
