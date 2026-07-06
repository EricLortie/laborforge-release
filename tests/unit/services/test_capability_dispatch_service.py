"""
Unit tests for the capability-based provider dispatch service
(``modules.services.capability_dispatch_service``).

The tests use a thin fake DB + fake ORM rows so we can exercise the
resolution logic directly without standing up Postgres. Each
``ProviderKindConfig`` here is a synthetic stand-in — we don't load
real YAML, we register fake kinds at test time so the test cases are
deterministic regardless of what's in
``imports/packages/platform/system/provider_kinds/``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional
from unittest.mock import MagicMock

import pytest
from pydantic import BaseModel

from modules.api._provider_kinds import ProviderKindConfig
from modules.services import capability_dispatch_service
from modules.services.capability_dispatch_service import (
    DispatchResult,
    NoCapableProviderError,
    declared_capabilities_by_kind,
    dispatch,
    dispatch_or_raise,
    kinds_for_capability,
)


# ─── Fakes ────────────────────────────────────────────────────────────


@dataclass
class _FakeProvider:
    id: int
    ecosystem_id: int = 1
    is_default: bool = False
    provider_name: str = "fake"


@dataclass
class _FakeBinding:
    agent_id: int
    primary_provider_id: Optional[int] = None
    override_provider_id: Optional[int] = None


class _FakeQuery:
    """Walks a list and supports .filter().first() and .filter(...).first()
    with very simple equality predicates."""

    def __init__(self, rows):
        self._rows = list(rows)
        self._predicates = []

    def filter(self, *predicates):
        self._predicates.extend(predicates)
        return self

    def first(self):
        for r in self._rows:
            if all(_eval_pred(p, r) for p in self._predicates):
                return r
        return None


def _eval_pred(pred, row):
    """Evaluate a synthetic predicate against a row.

    Predicates from our fake test schema look like
    ``("attr", op, value)``. The dispatch service emits real
    SQLAlchemy `BinaryExpression`/`is_(True)` etc. — but we monkey-patch
    the kind configs to use our fakes here, so the predicates flow from
    test code only. Each test passes raw lambdas wrapped as predicates.
    """
    return pred(row)


def _attr_eq(attr, value):
    """Return a predicate function that compares ``row.attr == value``."""
    return lambda r: getattr(r, attr, None) == value


def _is_default():
    return lambda r: r.is_default is True


class _FakeDB:
    """Routes ``.query(Model)`` to a per-class row list. The
    ``_resolve_provider_from_binding`` and ``_ecosystem_default`` helpers
    in the service use ``Model.id == X`` / ``Model.ecosystem_id == X`` /
    ``Model.is_default.is_(True)`` filters — but in our fakes those
    expressions don't exist. We monkey-patch via the
    ``register_for`` method that takes a list of providers + bindings.
    """

    def __init__(self):
        self._rows = {}

    def register(self, cls, rows):
        self._rows[cls] = rows

    def query(self, cls):
        return _FakeQuery(self._rows.get(cls, []))


# ─── Test plumbing ───────────────────────────────────────────────────


class _ToyRead(BaseModel):
    id: int = 0


class _ToyCreate(BaseModel):
    provider_name: str = ""


class _ToyUpdate(BaseModel):
    provider_name: Optional[str] = None


def _toy_config(
    *,
    kind: str,
    capabilities: tuple[str, ...],
    model_cls,
    binding_cls,
    binding_fk: str = "primary_provider_id",
    override_fk: Optional[str] = "override_provider_id",
) -> ProviderKindConfig:
    return ProviderKindConfig(
        kind=kind,
        display_name=kind.title(),
        description="",
        route_prefix=f"/{kind}-providers",
        tag=kind,
        model_cls=model_cls,
        binding_model_cls=binding_cls,
        binding_provider_fk_attr=binding_fk,
        binding_override_fk_attr=override_fk,
        read_schema_cls=_ToyRead,
        create_schema_cls=_ToyCreate,
        update_schema_cls=_ToyUpdate,
        declared_capabilities=capabilities,
    )


@pytest.fixture
def patch_kinds(monkeypatch):
    """Replace ``load_all_kinds`` with a synthetic registry for one
    test. The fixture returns a setter the test calls."""

    state = {}

    def _set(kinds_dict):
        state["kinds"] = kinds_dict

    monkeypatch.setattr(
        capability_dispatch_service,
        "load_all_kinds",
        lambda: state.get("kinds", {}),
    )
    return _set


# ─── Tests: kinds_for_capability ──────────────────────────────────────


def test_kinds_for_capability_returns_only_matching_kinds(patch_kinds):
    class A: ...
    class A_Binding: ...
    class B: ...
    class B_Binding: ...
    class C: ...
    class C_Binding: ...

    patch_kinds(
        {
            "alpha": _toy_config(
                kind="alpha",
                capabilities=("send_message",),
                model_cls=A,
                binding_cls=A_Binding,
            ),
            "beta": _toy_config(
                kind="beta",
                capabilities=("send_message", "create_issue"),
                model_cls=B,
                binding_cls=B_Binding,
            ),
            "gamma": _toy_config(
                kind="gamma",
                capabilities=("create_event",),
                model_cls=C,
                binding_cls=C_Binding,
            ),
        }
    )
    cfgs = kinds_for_capability("send_message")
    assert [c.kind for c in cfgs] == ["alpha", "beta"]


def test_kinds_for_capability_returns_empty_when_none_declare_it(patch_kinds):
    patch_kinds({})
    assert kinds_for_capability("nonexistent") == []


def test_kinds_for_capability_sorted_alphabetically(patch_kinds):
    class M1: ...
    class B1: ...
    class M2: ...
    class B2: ...

    patch_kinds(
        {
            "zeta": _toy_config(
                kind="zeta",
                capabilities=("ping",),
                model_cls=M1,
                binding_cls=B1,
            ),
            "alpha": _toy_config(
                kind="alpha",
                capabilities=("ping",),
                model_cls=M2,
                binding_cls=B2,
            ),
        }
    )
    cfgs = kinds_for_capability("ping")
    assert [c.kind for c in cfgs] == ["alpha", "zeta"]


# ─── Tests: dispatch — agent binding precedence ───────────────────────


def test_dispatch_uses_agent_binding_when_present(patch_kinds):
    class _Email: ...
    class _EmailBinding: ...

    cfg = _toy_config(
        kind="email",
        capabilities=("send_email",),
        model_cls=_Email,
        binding_cls=_EmailBinding,
    )
    patch_kinds({"email": cfg})

    provider_for_agent = _FakeProvider(id=10)
    other_provider = _FakeProvider(id=11, is_default=True)
    binding = _FakeBinding(agent_id=42, primary_provider_id=10)

    db = _FakeDB()
    db.register(_EmailBinding, [binding])
    db.register(_Email, [provider_for_agent, other_provider])

    # Monkey-patch the resolution helpers' SQLAlchemy expressions: in
    # production those use Model.id == X etc. The service queries
    # against (Binding.agent_id == X), then resolves via
    # Model.id == primary_id. With our fakes the predicates need to be
    # callable; the fixture above patches load_all_kinds, and the
    # helpers go through cls(). We swap them out via local subclassing.
    import modules.services.capability_dispatch_service as svc

    def _find_agent_binding(db, agent_id, cfg, alias=None):
        return next(
            (b for b in db.query(cfg.binding_model_cls)._rows if b.agent_id == agent_id),
            None,
        )

    def _resolve(db, binding, cfg):
        oid = getattr(binding, cfg.binding_override_fk_attr, None)
        if oid is not None:
            return next((p for p in db.query(cfg.model_cls)._rows if p.id == oid), None)
        pid = getattr(binding, cfg.binding_provider_fk_attr, None)
        return next((p for p in db.query(cfg.model_cls)._rows if p.id == pid), None)

    def _eco_default(db, ecosystem_id, cfg):
        return next(
            (
                p
                for p in db.query(cfg.model_cls)._rows
                if p.ecosystem_id == ecosystem_id and p.is_default
            ),
            None,
        )

    import unittest.mock as _mock

    with _mock.patch.object(svc, "_find_agent_binding", _find_agent_binding), \
         _mock.patch.object(svc, "_resolve_provider_from_binding", _resolve), \
         _mock.patch.object(svc, "_ecosystem_default", _eco_default):
        result = dispatch(agent_id=42, capability="send_email", db=db, ecosystem_id=1)

    assert result is not None
    assert result.provider is provider_for_agent
    assert result.kind == "email"
    assert result.capability == "send_email"
    assert result.source == "agent_binding"


def test_dispatch_uses_override_when_set(patch_kinds, monkeypatch):
    class _Email: ...
    class _EmailBinding: ...

    cfg = _toy_config(
        kind="email",
        capabilities=("send_email",),
        model_cls=_Email,
        binding_cls=_EmailBinding,
    )
    patch_kinds({"email": cfg})

    primary = _FakeProvider(id=10)
    override_target = _FakeProvider(id=99)
    binding = _FakeBinding(agent_id=42, primary_provider_id=10, override_provider_id=99)

    db = _FakeDB()
    db.register(_EmailBinding, [binding])
    db.register(_Email, [primary, override_target])

    import modules.services.capability_dispatch_service as svc

    monkeypatch.setattr(svc, "_find_agent_binding",
        lambda db, agent_id, cfg, alias=None: next((b for b in db.query(cfg.binding_model_cls)._rows if b.agent_id == agent_id), None))
    monkeypatch.setattr(svc, "_resolve_provider_from_binding",
        lambda db, binding, cfg: (
            next((p for p in db.query(cfg.model_cls)._rows if p.id == binding.override_provider_id), None)
            if binding.override_provider_id is not None
            else next((p for p in db.query(cfg.model_cls)._rows if p.id == binding.primary_provider_id), None)
        ))
    monkeypatch.setattr(svc, "_ecosystem_default", lambda *a, **k: None)

    result = dispatch(agent_id=42, capability="send_email", db=db, ecosystem_id=1)
    assert result.provider is override_target
    assert result.source == "agent_binding_override"


def test_dispatch_falls_back_to_ecosystem_default(patch_kinds, monkeypatch):
    class _Email: ...
    class _EmailBinding: ...

    cfg = _toy_config(
        kind="email",
        capabilities=("send_email",),
        model_cls=_Email,
        binding_cls=_EmailBinding,
    )
    patch_kinds({"email": cfg})

    default_provider = _FakeProvider(id=7, ecosystem_id=1, is_default=True)
    db = _FakeDB()
    db.register(_EmailBinding, [])  # agent has no binding
    db.register(_Email, [default_provider])

    import modules.services.capability_dispatch_service as svc

    monkeypatch.setattr(svc, "_find_agent_binding", lambda db, agent_id, cfg, alias=None: None)
    monkeypatch.setattr(svc, "_resolve_provider_from_binding", lambda *a, **k: None)
    monkeypatch.setattr(
        svc,
        "_ecosystem_default",
        lambda db, ecosystem_id, cfg: next(
            (p for p in db.query(cfg.model_cls)._rows if p.ecosystem_id == ecosystem_id and p.is_default),
            None,
        ),
    )

    result = dispatch(agent_id=42, capability="send_email", db=db, ecosystem_id=1)
    assert result.provider is default_provider
    assert result.source == "ecosystem_default"


def test_dispatch_returns_none_when_no_kind_declares_capability(patch_kinds):
    patch_kinds({})
    assert dispatch(agent_id=42, capability="does_not_exist", db=_FakeDB(), ecosystem_id=1) is None


def test_dispatch_returns_none_when_no_provider_matches(patch_kinds, monkeypatch):
    class _Email: ...
    class _EmailBinding: ...

    cfg = _toy_config(
        kind="email",
        capabilities=("send_email",),
        model_cls=_Email,
        binding_cls=_EmailBinding,
    )
    patch_kinds({"email": cfg})

    import modules.services.capability_dispatch_service as svc

    monkeypatch.setattr(svc, "_find_agent_binding", lambda *a, **k: None)
    monkeypatch.setattr(svc, "_resolve_provider_from_binding", lambda *a, **k: None)
    monkeypatch.setattr(svc, "_ecosystem_default", lambda *a, **k: None)

    result = dispatch(agent_id=42, capability="send_email", db=_FakeDB(), ecosystem_id=1)
    assert result is None


# ─── Tests: dispatch_or_raise ────────────────────────────────────────


def test_dispatch_or_raise_raises_when_no_match(patch_kinds):
    class _Email: ...
    class _EmailBinding: ...

    cfg = _toy_config(
        kind="email",
        capabilities=("send_email",),
        model_cls=_Email,
        binding_cls=_EmailBinding,
    )
    patch_kinds({"email": cfg})

    import modules.services.capability_dispatch_service as svc

    with pytest.MonkeyPatch.context() as m:
        m.setattr(svc, "_find_agent_binding", lambda *a, **k: None)
        m.setattr(svc, "_resolve_provider_from_binding", lambda *a, **k: None)
        m.setattr(svc, "_ecosystem_default", lambda *a, **k: None)

        with pytest.raises(NoCapableProviderError) as exc:
            dispatch_or_raise(agent_id=42, capability="send_email", db=_FakeDB(), ecosystem_id=1)

    err = exc.value
    assert err.capability == "send_email"
    assert err.agent_id == 42
    assert err.ecosystem_id == 1
    assert err.kinds_checked == ["email"]


# ─── Tests: alias-aware dispatch (PR 9) ──────────────────────────────


@dataclass
class _AliasBinding:
    agent_id: int
    primary_provider_id: Optional[int] = None
    override_provider_id: Optional[int] = None
    alias: Optional[str] = None


def _alias_aware_find(db, agent_id, cfg, alias=None):
    return next(
        (
            b
            for b in db.query(cfg.binding_model_cls)._rows
            if b.agent_id == agent_id
            and (alias is None or getattr(b, "alias", None) == alias)
        ),
        None,
    )


def _resolve_primary(db, binding, cfg):
    return next(
        (
            p
            for p in db.query(cfg.model_cls)._rows
            if p.id == binding.primary_provider_id
        ),
        None,
    )


def test_dispatch_with_alias_picks_matching_binding(patch_kinds, monkeypatch):
    """When alias='work' is passed, prefer the binding row whose
    ``alias`` column matches."""

    class _Email: ...
    class _EmailBinding: ...

    cfg = _toy_config(
        kind="email",
        capabilities=("send_email",),
        model_cls=_Email,
        binding_cls=_EmailBinding,
    )
    patch_kinds({"email": cfg})

    work_provider = _FakeProvider(id=10)
    personal_provider = _FakeProvider(id=11)
    work_binding = _AliasBinding(agent_id=42, primary_provider_id=10, alias="work")
    personal_binding = _AliasBinding(
        agent_id=42, primary_provider_id=11, alias="personal"
    )

    db = _FakeDB()
    db.register(_EmailBinding, [work_binding, personal_binding])
    db.register(_Email, [work_provider, personal_provider])

    import modules.services.capability_dispatch_service as svc

    monkeypatch.setattr(svc, "_find_agent_binding", _alias_aware_find)
    monkeypatch.setattr(svc, "_resolve_provider_from_binding", _resolve_primary)
    monkeypatch.setattr(svc, "_ecosystem_default", lambda *a, **k: None)

    result = dispatch(
        agent_id=42,
        capability="send_email",
        db=db,
        ecosystem_id=1,
        alias="work",
    )
    assert result.provider is work_provider
    assert result.source == "agent_binding_alias"


def test_dispatch_with_alias_returns_none_if_no_matching_binding(
    patch_kinds, monkeypatch
):
    """When alias is given but no binding has it, dispatch returns None
    rather than falling through to the ecosystem default."""

    class _Email: ...
    class _EmailBinding: ...

    cfg = _toy_config(
        kind="email",
        capabilities=("send_email",),
        model_cls=_Email,
        binding_cls=_EmailBinding,
    )
    patch_kinds({"email": cfg})

    eco_default = _FakeProvider(id=99, is_default=True)
    binding = _AliasBinding(
        agent_id=42, primary_provider_id=10, alias="personal"
    )

    db = _FakeDB()
    db.register(_EmailBinding, [binding])
    db.register(_Email, [eco_default])

    import modules.services.capability_dispatch_service as svc

    monkeypatch.setattr(svc, "_find_agent_binding", _alias_aware_find)
    monkeypatch.setattr(svc, "_resolve_provider_from_binding", lambda *a, **k: None)
    monkeypatch.setattr(
        svc, "_ecosystem_default", lambda db, ecosystem_id, cfg: eco_default
    )

    result = dispatch(
        agent_id=42,
        capability="send_email",
        db=db,
        ecosystem_id=1,
        alias="work",
    )
    assert result is None


# ─── Tests: declared_capabilities_by_kind ────────────────────────────


def test_declared_capabilities_by_kind_uses_yaml_declarations(patch_kinds):
    class A: ...
    class A_B: ...
    class B: ...
    class B_B: ...

    patch_kinds(
        {
            "calendar": _toy_config(
                kind="calendar",
                capabilities=("create_event", "free_busy_query"),
                model_cls=A,
                binding_cls=A_B,
            ),
            "email": _toy_config(
                kind="email",
                capabilities=("send_email",),
                model_cls=B,
                binding_cls=B_B,
            ),
        }
    )
    out = declared_capabilities_by_kind()
    assert out == {
        "calendar": ["create_event", "free_busy_query"],
        "email": ["send_email"],
    }
