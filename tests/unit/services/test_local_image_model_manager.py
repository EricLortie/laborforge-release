"""Unit tests for the local image model manager (served discovery).

Covers the name/size heuristics and the gating contract: not-applicable when no
local engine, soft-empty when unreachable, installed filtered out of installable.
"""

from __future__ import annotations

from modules.services.local_image_model_manager import (
    LocalImageModelManager,
    _is_image_model,
    _size_class,
)


def test_is_image_model():
    assert _is_image_model("sd-1.5-ggml")
    assert _is_image_model("flux.1-schnell")
    assert _is_image_model("stable-diffusion-3-medium")
    assert not _is_image_model("qwen2.5:7b")
    assert not _is_image_model("whisper-large")


def test_size_class_families():
    assert "CPU-friendly" in _size_class("sd-1.5-ggml")
    assert "GB" in _size_class("flux.1-dev")  # non-quant flux → GPU-class


def test_discover_not_applicable_when_no_local_engine(monkeypatch):
    m = LocalImageModelManager(db=None, ecosystem_id=1)
    monkeypatch.setattr(m, "_resolve_local_endpoint", lambda: None)
    r = m.discover()
    assert r["applicable"] is False
    assert r["installed"] == [] and r["installable"] == []


def test_discover_soft_when_unreachable(monkeypatch):
    m = LocalImageModelManager(db=None, ecosystem_id=1)
    monkeypatch.setattr(m, "_resolve_local_endpoint", lambda: "http://localai:8080")
    monkeypatch.setattr(m, "_reachable", lambda ep: False)
    r = m.discover()
    assert r["applicable"] is True
    assert r["engine_reachable"] is False
    assert r["installed"] == []


def test_install_requires_name():
    m = LocalImageModelManager(db=None, ecosystem_id=1)
    assert m.install("")["accepted"] is False


def test_install_soft_when_no_engine(monkeypatch):
    m = LocalImageModelManager(db=None, ecosystem_id=1)
    monkeypatch.setattr(m, "_resolve_local_endpoint", lambda: None)
    r = m.install("sd-1.5-ggml")
    assert r["accepted"] is False
    assert "reason" in r


def test_install_soft_when_unreachable(monkeypatch):
    m = LocalImageModelManager(db=None, ecosystem_id=1)
    monkeypatch.setattr(m, "_resolve_local_endpoint", lambda: "http://localai:8080")
    monkeypatch.setattr(m, "_reachable", lambda ep: False)
    r = m.install("sd-1.5-ggml")
    assert r["accepted"] is False


def test_discover_filters_installed_out_of_installable(monkeypatch):
    m = LocalImageModelManager(db=None, ecosystem_id=1)
    monkeypatch.setattr(m, "_resolve_local_endpoint", lambda: "http://localai:8080")
    monkeypatch.setattr(m, "_reachable", lambda ep: True)
    monkeypatch.setattr(m, "_installed", lambda ep: [{"id": "sd-1.5-ggml", "installed": True, "size_class": "x"}])
    monkeypatch.setattr(
        m, "_installable",
        lambda ep: [
            {"id": "flux.1-schnell", "installed": False, "size_class": "y"},
            {"id": "sd-1.5-ggml", "installed": False, "size_class": "z"},
        ],
    )
    r = m.discover()
    assert r["engine_reachable"] is True
    assert [x["id"] for x in r["installed"]] == ["sd-1.5-ggml"]
    assert [x["id"] for x in r["installable"]] == ["flux.1-schnell"]
