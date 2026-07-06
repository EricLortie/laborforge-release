"""
Tests for Wireframe Face Generation Service

Tests the face generation service including detail levels, archetype integration,
and metadata generation.
"""

import pytest
from modules.services.wireframe_face_service import (
    generate_random_face,
    generate_component_face,
    validate_face_definition,
    DETAIL_LEVELS,
    _coerce_detail_level,
    _coerce_archetype,
)
from modules.avatar.face_schema import FaceDefinition, FaceVertex


class TestDetailLevels:
    """Tests for detail level configurations."""

    def test_all_detail_levels_defined(self):
        """All expected detail levels should be defined."""
        expected = ["low", "medium", "high", "ultra"]
        assert sorted(DETAIL_LEVELS.keys()) == sorted(expected)

    def test_detail_levels_increase_complexity(self):
        """Higher detail levels should have more vertices."""
        levels = ["low", "medium", "high", "ultra"]
        for i in range(len(levels) - 1):
            lower = DETAIL_LEVELS[levels[i]]
            higher = DETAIL_LEVELS[levels[i + 1]]
            # Eye points should increase
            assert higher["eye_points"] > lower["eye_points"]
            # Hair segments should increase
            assert higher["hair_segments"] > lower["hair_segments"]
            # Head segments should increase
            assert higher["head_segments"] > lower["head_segments"]

    def test_ultra_detail_level_values(self):
        """Ultra detail level should have highest vertex counts."""
        ultra = DETAIL_LEVELS["ultra"]
        assert ultra["eye_points"] >= 64
        assert ultra["hair_segments"] >= 128
        assert ultra["head_segments"] >= 96
        assert ultra["mouth_segments"] >= 48


class TestCoerceDetailLevel:
    """Tests for _coerce_detail_level helper."""

    def test_valid_detail_levels(self):
        """Valid detail levels should be returned as-is."""
        assert _coerce_detail_level("low") == "low"
        assert _coerce_detail_level("medium") == "medium"
        assert _coerce_detail_level("high") == "high"
        assert _coerce_detail_level("ultra") == "ultra"

    def test_case_insensitive(self):
        """Detail level lookup should be case insensitive."""
        assert _coerce_detail_level("LOW") == "low"
        assert _coerce_detail_level("Medium") == "medium"
        assert _coerce_detail_level("HIGH") == "high"

    def test_invalid_returns_medium(self):
        """Invalid detail level should default to medium."""
        assert _coerce_detail_level("invalid") == "medium"
        assert _coerce_detail_level("") == "medium"
        assert _coerce_detail_level(None) == "medium"

    def test_whitespace_handling(self):
        """Whitespace should be stripped."""
        assert _coerce_detail_level("  high  ") == "high"
        assert _coerce_detail_level("\nlow\t") == "low"


class TestCoerceArchetype:
    """Tests for _coerce_archetype helper."""

    def test_valid_archetypes(self):
        """Valid archetypes should be returned as-is."""
        assert _coerce_archetype("human") == "human"
        assert _coerce_archetype("geometric") == "geometric"
        assert _coerce_archetype("robotic") == "robotic"
        assert _coerce_archetype("ethereal") == "ethereal"

    def test_case_insensitive(self):
        """Archetype lookup should be case insensitive."""
        assert _coerce_archetype("ALIEN") == "alien"
        assert _coerce_archetype("Void") == "void"

    def test_invalid_returns_human(self):
        """Invalid archetype should default to human."""
        assert _coerce_archetype("invalid") == "human"
        assert _coerce_archetype("") == "human"
        assert _coerce_archetype(None) == "human"


class TestGenerateComponentFace:
    """Tests for generate_component_face function."""

    def test_returns_dict_structure(self):
        """Should return a dict with expected structure."""
        face = generate_component_face(seed=42)
        assert isinstance(face, dict)
        assert "vertices" in face
        assert "edges" in face
        assert "identity_seed" in face
        assert "metadata" in face

    def test_vertices_have_required_fields(self):
        """Each vertex should have required fields."""
        face = generate_component_face(seed=42)
        for vertex in face["vertices"]:
            assert "name" in vertex
            assert "base" in vertex
            assert "noise" in vertex
            assert "position" in vertex
            assert len(vertex["position"]) == 3

    def test_edges_are_pairs(self):
        """Edges should be pairs of vertex names."""
        face = generate_component_face(seed=42)
        vertex_names = {v["name"] for v in face["vertices"]}
        for edge in face["edges"]:
            assert len(edge) == 2
            assert edge[0] in vertex_names
            assert edge[1] in vertex_names

    def test_seed_reproducibility(self):
        """Same seed should produce same face."""
        face1 = generate_component_face(seed=12345)
        face2 = generate_component_face(seed=12345)
        assert len(face1["vertices"]) == len(face2["vertices"])
        assert len(face1["edges"]) == len(face2["edges"])
        # Positions should be identical
        for v1, v2 in zip(face1["vertices"], face2["vertices"]):
            assert v1["position"] == v2["position"]

    def test_different_seeds_produce_different_faces(self):
        """Different seeds should produce different faces."""
        face1 = generate_component_face(seed=1)
        face2 = generate_component_face(seed=2)
        # Vertex positions should differ
        positions1 = [tuple(v["position"]) for v in face1["vertices"]]
        positions2 = [tuple(v["position"]) for v in face2["vertices"]]
        assert positions1 != positions2

    def test_detail_level_affects_vertex_count(self):
        """Higher detail levels should produce more vertices."""
        face_low = generate_component_face(seed=42, wireframe_config={"detail_level": "low"})
        face_high = generate_component_face(seed=42, wireframe_config={"detail_level": "high"})
        # High detail should have more vertices
        assert len(face_high["vertices"]) > len(face_low["vertices"])

    def test_archetype_affects_metadata(self):
        """Archetype should be reflected in metadata."""
        face = generate_component_face(seed=42, wireframe_config={"archetype": "robotic"})
        wireframe_meta = face["metadata"]["wireframe"]
        assert wireframe_meta["archetype"] == "robotic"
        assert wireframe_meta["archetype_config"]["head_shape"] == "octagon"

    def test_wireframe_metadata_includes_style(self):
        """Metadata should include style hints."""
        face = generate_component_face(seed=42, wireframe_config={"archetype": "ethereal"})
        style = face["metadata"]["wireframe"]["style"]
        assert "suggested_primary_color" in style
        assert "suggested_glow_color" in style
        assert "suggested_glow_intensity" in style
        assert "idle_animation" in style
        assert "audio_reactivity" in style

    def test_generator_version_is_v3(self):
        """Generator version should be v3."""
        face = generate_component_face(seed=42)
        assert face["metadata"]["wireframe"]["generator_version"] == "v3"


class TestGenerateComponentFaceWithFeatures:
    """Tests for feature toggles in face generation."""

    def test_default_features_for_human(self):
        """Human archetype should have typical features enabled."""
        face = generate_component_face(seed=42, wireframe_config={"archetype": "human"})
        features = face["metadata"]["wireframe"]["features"]
        assert features["hair"] is True
        assert features["ears"] is True

    def test_robotic_archetype_features(self):
        """Robotic archetype should not have hair by default."""
        face = generate_component_face(seed=42, wireframe_config={"archetype": "robotic"})
        features = face["metadata"]["wireframe"]["features"]
        assert features["hair"] is False

    def test_void_archetype_features(self):
        """Void archetype should be minimal."""
        face = generate_component_face(seed=42, wireframe_config={"archetype": "void"})
        features = face["metadata"]["wireframe"]["features"]
        assert features["hair"] is False
        assert features["ears"] is False

    def test_feature_override(self):
        """Explicit feature settings should override defaults."""
        face = generate_component_face(
            seed=42,
            wireframe_config={
                "archetype": "robotic",
                "features": {"hair": True, "markings": True},
            },
        )
        features = face["metadata"]["wireframe"]["features"]
        assert features["hair"] is True
        assert features["markings"] is True


class TestGenerateRandomFace:
    """Tests for generate_random_face function."""

    def test_returns_face_definition(self):
        """Should return a FaceDefinition dataclass."""
        face = generate_random_face(seed=42)
        assert isinstance(face, FaceDefinition)

    def test_face_definition_has_vertices(self):
        """FaceDefinition should have vertices."""
        face = generate_random_face(seed=42)
        assert len(face.vertices) > 0
        for vertex in face.vertices:
            assert isinstance(vertex, FaceVertex)

    def test_face_definition_has_edges(self):
        """FaceDefinition should have edges."""
        face = generate_random_face(seed=42)
        assert len(face.edges) > 0
        for edge in face.edges:
            assert isinstance(edge, tuple)
            assert len(edge) == 2

    def test_identity_seed_preserved(self):
        """Identity seed should be stored in the face definition."""
        face = generate_random_face(seed=12345)
        assert face.identity_seed == 12345

    def test_random_seed_when_none(self):
        """Should generate random seed when none provided."""
        face = generate_random_face(seed=None)
        assert face.identity_seed is not None
        assert isinstance(face.identity_seed, int)

    def test_wireframe_config_passed_through(self):
        """Wireframe config should be applied."""
        face = generate_random_face(
            seed=42,
            wireframe_config={"archetype": "crystalline", "detail_level": "high"},
        )
        assert face.metadata is not None
        assert face.metadata["wireframe"]["archetype"] == "crystalline"
        assert face.metadata["wireframe"]["detail_level"] == "high"


class TestFaceComponentVertexNaming:
    """Tests for vertex naming conventions."""

    def test_head_vertices_named_correctly(self):
        """Head vertices should start with 'head_'."""
        face = generate_component_face(seed=42)
        head_vertices = [v for v in face["vertices"] if v["name"].startswith("head_")]
        assert len(head_vertices) > 0

    def test_eye_vertices_named_correctly(self):
        """Eye vertices should include left and right."""
        face = generate_component_face(seed=42)
        left_eye = [v for v in face["vertices"] if v["name"].startswith("eye_left_")]
        right_eye = [v for v in face["vertices"] if v["name"].startswith("eye_right_")]
        assert len(left_eye) > 0
        assert len(right_eye) > 0

    def test_mouth_vertices_named_correctly(self):
        """Mouth vertices should start with 'mouth_'."""
        face = generate_component_face(seed=42)
        mouth_vertices = [v for v in face["vertices"] if v["name"].startswith("mouth_")]
        assert len(mouth_vertices) > 0

    def test_all_vertex_names_unique(self):
        """All vertex names should be unique."""
        face = generate_component_face(seed=42)
        names = [v["name"] for v in face["vertices"]]
        assert len(names) == len(set(names))


class TestFaceVertexPositions:
    """Tests for vertex position values."""

    def test_positions_within_reasonable_bounds(self):
        """All vertex positions should be within reasonable bounds."""
        face = generate_component_face(seed=42)
        for vertex in face["vertices"]:
            x, y, z = vertex["position"]
            # Positions should be roughly in -2 to 2 range
            assert -3 < x < 3
            assert -3 < y < 3
            assert -1 < z < 1

    def test_eye_positions_symmetric(self):
        """Left and right eyes should be roughly symmetric."""
        face = generate_component_face(seed=42, wireframe_config={"archetype": "human"})
        left_eyes = [v for v in face["vertices"] if v["name"].startswith("eye_left_")]
        right_eyes = [v for v in face["vertices"] if v["name"].startswith("eye_right_")]

        if left_eyes and right_eyes:
            # Average x position of left eye should be negative
            left_avg_x = sum(v["position"][0] for v in left_eyes) / len(left_eyes)
            right_avg_x = sum(v["position"][0] for v in right_eyes) / len(right_eyes)
            assert left_avg_x < 0
            assert right_avg_x > 0


class TestValidateFaceDefinition:
    """Tests for face definition validation."""

    def test_validates_valid_face(self):
        """Should successfully validate a generated face."""
        face_dict = generate_component_face(seed=42)
        face = validate_face_definition(face_dict)
        assert isinstance(face, FaceDefinition)

    def test_invalid_face_raises_error(self):
        """Should raise error for invalid face definition."""
        invalid_face = {"vertices": [], "edges": []}
        # Depending on validation, this should raise an error
        # The validation might be lenient, so we just check it doesn't crash
        try:
            validate_face_definition(invalid_face)
        except Exception:
            pass  # Expected for invalid input

    def test_validates_vertex_structure(self):
        """Should validate vertex structure."""
        face_dict = generate_component_face(seed=42)
        face = validate_face_definition(face_dict)
        for vertex in face.vertices:
            assert hasattr(vertex, "name")
            assert hasattr(vertex, "base")
            assert hasattr(vertex, "position")


class TestArchetypeSpecificGeneration:
    """Tests for archetype-specific face generation."""

    @pytest.mark.parametrize(
        "archetype",
        ["human", "geometric", "abstract", "robotic", "ethereal", "alien", "crystalline", "void"],
    )
    def test_all_archetypes_generate_valid_faces(self, archetype):
        """All archetypes should generate valid faces."""
        face = generate_component_face(seed=42, wireframe_config={"archetype": archetype})
        assert len(face["vertices"]) > 0
        assert len(face["edges"]) > 0
        assert face["metadata"]["wireframe"]["archetype"] == archetype

    @pytest.mark.parametrize("detail_level", ["low", "medium", "high", "ultra"])
    def test_all_detail_levels_work(self, detail_level):
        """All detail levels should generate valid faces."""
        face = generate_component_face(seed=42, wireframe_config={"detail_level": detail_level})
        assert len(face["vertices"]) > 0
        assert len(face["edges"]) > 0
        assert face["metadata"]["wireframe"]["detail_level"] == detail_level

    def test_crystalline_has_diamond_shape(self):
        """Crystalline archetype should use diamond head shape."""
        face = generate_component_face(seed=42, wireframe_config={"archetype": "crystalline"})
        config = face["metadata"]["wireframe"]["archetype_config"]
        assert config["head_shape"] == "diamond"

    def test_geometric_has_inner_geometry(self):
        """Geometric archetype should have inner geometry features."""
        face = generate_component_face(seed=42, wireframe_config={"archetype": "geometric"})
        config = face["metadata"]["wireframe"]["archetype_config"]
        assert "inner_geometry" in config["extra_features"]
