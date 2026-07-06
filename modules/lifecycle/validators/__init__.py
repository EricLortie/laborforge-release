"""Concrete save-time validators registered via ``@validates_save``.

Importing this package imports every validator module, which triggers
the ``@validates_save`` decorators and populates the registry. The
registry is then consumed by ``modules/lifecycle/dispatcher.py`` during
SQLAlchemy ``before_flush``.

Why submodules per entity
-------------------------
Keeps the per-entity validators short, testable, and findable. A new
Agent validator goes in ``agent_model.py``; a new Ecosystem validator
goes in ``ecosystem_config.py``; etc. The registry doesn't care about
file layout — these submodule boundaries are for humans.

Add a new validator: create a file here, decorate the function with
``@validates_save(Model, on=...)``, then add the import to the
``# noqa: F401`` block below.
"""

from __future__ import annotations

# Import each validator module to trigger @validates_save registration.
# The `noqa: F401` suppresses "imported but unused" — the side effect
# (decorator registration) is the entire purpose of the import.
from modules.lifecycle.validators import agent_model as _agent_model  # noqa: F401
