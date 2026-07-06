"""Single source of truth for environment classification.

The platform's dangerous dev conveniences (fallback secrets, auth bypasses)
historically gated on ad-hoc readings of the ``ENVIRONMENT`` variable with
inconsistent polarity: some modules treated *unset* as development (fail-open),
others as production (fail-closed). This module standardizes the fail-closed
reading: **an unset or unrecognized environment is production**. A deployment
must explicitly say ``ENVIRONMENT=development`` to unlock dev behavior.

Use ``is_production()`` everywhere instead of comparing the raw env string.
"""

from __future__ import annotations

import os

# Environments that unlock development conveniences. Anything else — including
# unset, empty, typos, and "staging" — is treated as production. Keep this set
# in sync with operator docs (docker/env.template).
NON_PRODUCTION_ENVS = frozenset({"development", "dev", "local", "test", "testing"})


def get_effective_environment() -> str:
    """The classified environment string, fail-closed.

    Returns the lowercased ``ENVIRONMENT`` value, or ``"production"`` when the
    variable is unset/empty — a deployment that doesn't say what it is gets
    production strictness.
    """
    raw = (os.getenv("ENVIRONMENT") or "").strip().lower()
    return raw or "production"


def is_production(environment: str | None = None) -> bool:
    """Is this (or the current) environment production-grade?

    ``environment=None`` reads the process env via
    :func:`get_effective_environment`. An explicit empty/unknown string is
    production (fail-closed).
    """
    if environment is None:
        env = get_effective_environment()
    else:
        env = (environment or "").strip().lower() or "production"
    return env not in NON_PRODUCTION_ENVS
