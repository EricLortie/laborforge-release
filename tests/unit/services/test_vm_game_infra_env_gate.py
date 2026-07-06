"""The VM/game-infra platform exception (polygone) is a DEV/LOCAL concept. On
production it must NOT apply — polygone is an ordinary non-platform tenant there,
so it doesn't inherit admin credentials or the donated key pool. Fail-closed:
unclassifiable env → production → no exception.
"""
from __future__ import annotations

from types import SimpleNamespace

import modules.platform_ecosystem_constants as pec
import modules.security.environment as env


def test_slugs_present_in_dev(monkeypatch):
    monkeypatch.setattr(env, "is_production", lambda environment=None: False)
    assert "polygone" in pec.vm_game_infra_slugs()


def test_slugs_empty_in_prod(monkeypatch):
    monkeypatch.setattr(env, "is_production", lambda environment=None: True)
    assert pec.vm_game_infra_slugs() == frozenset()


def test_polygone_not_vm_game_on_prod(monkeypatch):
    monkeypatch.setattr(env, "is_production", lambda environment=None: True)
    poly = SimpleNamespace(is_platform=False, slug="polygone")
    assert pec.ecosystem_allows_vm_game_infra(poly) is False


def test_polygone_vm_game_in_dev(monkeypatch):
    monkeypatch.setattr(env, "is_production", lambda environment=None: False)
    poly = SimpleNamespace(is_platform=False, slug="polygone")
    assert pec.ecosystem_allows_vm_game_infra(poly) is True


def test_core_platform_eco_unaffected(monkeypatch):
    monkeypatch.setattr(env, "is_production", lambda environment=None: True)
    admin = SimpleNamespace(is_platform=True, slug="admin")
    assert pec.ecosystem_allows_vm_game_infra(admin) is True


def test_fail_closed_when_env_unclassifiable(monkeypatch):
    def boom(environment=None):
        raise RuntimeError("cannot classify")

    monkeypatch.setattr(env, "is_production", boom)
    assert pec.vm_game_infra_slugs() == frozenset()
