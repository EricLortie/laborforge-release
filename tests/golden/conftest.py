"""Pytest configuration for the golden-conversation eval suite.

Loads `corpus.yaml` once per test session and exposes individual entries as
parametrized test inputs. The corpus is a static fixture file — see the
module docstring at the top of `corpus.yaml` for the schema.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest
import yaml


_CORPUS_PATH = Path(__file__).parent / "corpus.yaml"


@pytest.fixture(scope="session")
def golden_corpus() -> List[Dict[str, Any]]:
    """Load the curated golden-conversation set as a list of dicts."""
    with _CORPUS_PATH.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, list) or not data:
        raise RuntimeError(
            f"Golden corpus at {_CORPUS_PATH} must be a non-empty list of entries"
        )
    return data
