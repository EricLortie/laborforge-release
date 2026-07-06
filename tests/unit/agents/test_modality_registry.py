"""Unit tests for the capability→modality registry and its pure decision logic.

These are dependency-light (the registry imports only stdlib), so they fully
exercise the gating behaviour without the ORM.
"""
from modules.agents.modality_registry import (
    MODALITY_REGISTRY,
    Modality,
    capability_satisfied,
    evaluate_modalities,
    modality_capabilities_satisfied,
)

VALID_GATES = {"always", "tool", "declared", "fusion", "manual"}


def _by_key(results):
    return {r["key"]: r for r in results}


class TestRegistryIntegrity:
    def test_keys_are_unique(self):
        keys = [m.key for m in MODALITY_REGISTRY]
        assert len(keys) == len(set(keys))

    def test_gates_are_valid(self):
        for m in MODALITY_REGISTRY:
            assert m.gate in VALID_GATES, f"{m.key} has invalid gate {m.gate}"

    def test_tool_and_declared_gates_declare_capabilities(self):
        for m in MODALITY_REGISTRY:
            if m.gate in ("tool", "declared"):
                assert m.capabilities, f"{m.key} ({m.gate}) must declare capabilities"

    def test_manual_gates_name_a_check(self):
        for m in MODALITY_REGISTRY:
            if m.gate == "manual":
                assert m.manual_check, f"{m.key} (manual) must name a manual_check"

    def test_chat_is_always_present(self):
        assert any(m.key == "chat" and m.gate == "always" for m in MODALITY_REGISTRY)

    def test_start_modes_are_the_interaction_set(self):
        # Only the interaction modes a person picks to START a conversation carry
        # start_mode=True. Capabilities (memory, web search, documents, …) are
        # exercised within a chat, not selected up front — the launchpad shows
        # only start modes, so this set is load-bearing for that filter.
        start = {m.key for m in MODALITY_REGISTRY if m.start_mode}
        assert start == {"chat", "voice", "generate_image", "generate_video"}


class TestCapabilitySatisfied:
    def test_exact_match(self):
        assert capability_satisfied("media.generate_image", {"media.generate_image"})

    def test_category_grant(self):
        assert capability_satisfied("media.generate_image", {"media"})

    def test_wildcard_grant(self):
        assert capability_satisfied("media.generate_image", {"media.*"})

    def test_global_grant(self):
        assert capability_satisfied("anything.at_all", {"*"})

    def test_miss(self):
        assert not capability_satisfied("media.generate_image", {"content.read"})

    def test_empty_required_is_false(self):
        assert not capability_satisfied("", {"*"})

    def test_whitespace_and_blanks_ignored(self):
        assert capability_satisfied("media.generate_image", {"  media.generate_image  ", ""})

    def test_modality_any_match(self):
        analyze = next(m for m in MODALITY_REGISTRY if m.key == "analyze_image")
        # analyze_image declares two caps; either should satisfy.
        assert modality_capabilities_satisfied(analyze, {"media.extract_text"})
        assert not modality_capabilities_satisfied(analyze, {"content.read"})


class TestEvaluateModalities:
    def test_chat_always_enabled(self):
        res = _by_key(evaluate_modalities(declared=[], surface_caps=set()))
        assert res["chat"]["enabled"] is True
        assert res["chat"]["reason"] is None

    def test_tool_modality_needs_declared_and_surface(self):
        # Declared + backed by a live tool → enabled.
        res = _by_key(evaluate_modalities(
            declared=["media.generate_image"],
            surface_caps=["media.generate_image"],
        ))
        assert res["generate_image"]["enabled"] is True
        assert res["generate_image"]["surface_verified"] is True

    def test_tool_modality_declared_but_no_tool(self):
        # Declared but NOT backed by any live tool → disabled (no dead tiles).
        res = _by_key(evaluate_modalities(
            declared=["media.generate_image"],
            surface_caps=set(),  # surface known, but empty
        ))
        assert res["generate_image"]["enabled"] is False
        assert res["generate_image"]["reason"] == "no_tool"

    def test_tool_modality_not_declared(self):
        res = _by_key(evaluate_modalities(
            declared=[],
            surface_caps=["media.generate_image"],
        ))
        assert res["generate_image"]["enabled"] is False
        assert res["generate_image"]["reason"] == "capability_missing"

    def test_surface_unknown_falls_back_to_declared(self):
        # surface_caps=None → can't verify tools; don't blank, fall back to declared.
        res = _by_key(evaluate_modalities(
            declared=["media.generate_image"],
            surface_caps=None,
        ))
        assert res["generate_image"]["enabled"] is True
        assert res["generate_image"]["surface_verified"] is False

    def test_declared_gate_ignores_surface(self):
        res = _by_key(evaluate_modalities(declared=["memory.recall"], surface_caps=set()))
        assert res["memory"]["enabled"] is True

    def test_fusion_gate(self):
        off = _by_key(evaluate_modalities(declared=[], surface_caps=set(), fusion=False))
        assert off["deliberate"]["enabled"] is False
        assert off["deliberate"]["reason"] == "not_granted"
        on = _by_key(evaluate_modalities(declared=[], surface_caps=set(), fusion=True))
        assert on["deliberate"]["enabled"] is True

    def test_manual_voice_gate(self):
        off = _by_key(evaluate_modalities(declared=[], surface_caps=set(), manual_flags={"voice": False}))
        assert off["voice"]["enabled"] is False
        on = _by_key(evaluate_modalities(declared=[], surface_caps=set(), manual_flags={"voice": True}))
        assert on["voice"]["enabled"] is True
        assert on["voice"]["presentation_mode"] == "voice"

    def test_category_grant_enables_tool_modality(self):
        # A broad `media` category grant + a media tool in the surface.
        res = _by_key(evaluate_modalities(
            declared=["media"],
            surface_caps=["media.generate_image"],
        ))
        assert res["generate_image"]["enabled"] is True

    def test_mode_narrowing_disables_disallowed(self):
        # Everything declared + backed, but the active mode only allows content.*
        res = _by_key(evaluate_modalities(
            declared=["media.generate_image", "content.read"],
            surface_caps=["media.generate_image", "content.read"],
            mode_allowed_capabilities=["content.read"],
        ))
        assert res["generate_image"]["enabled"] is False
        assert res["generate_image"]["reason"] == "mode_restricted"
        assert res["documents"]["enabled"] is True

    def test_mode_narrowing_does_not_touch_non_capability_modalities(self):
        # chat (always) survives an active mode narrowing.
        res = _by_key(evaluate_modalities(
            declared=[],
            surface_caps=set(),
            mode_allowed_capabilities=["content.read"],
        ))
        assert res["chat"]["enabled"] is True

    def test_returns_every_registry_entry(self):
        res = evaluate_modalities(declared=[], surface_caps=set())
        assert len(res) == len(MODALITY_REGISTRY)

    def test_start_mode_flag_surfaced_in_output(self):
        # The launchpad filters on this flag, so it must round-trip through
        # evaluate_modalities (not just live on the dataclass).
        res = _by_key(evaluate_modalities(declared=["*"], surface_caps=None))
        assert res["chat"]["start_mode"] is True
        assert res["voice"]["start_mode"] is True
        assert res["generate_image"]["start_mode"] is True
        assert res["memory"]["start_mode"] is False
        assert res["web_search"]["start_mode"] is False
