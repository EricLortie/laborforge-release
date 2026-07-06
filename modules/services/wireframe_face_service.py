"""
Wireframe Face Generation Service

Generates procedural wireframe faces with identity noise.
Backend generates once, stores full face_definition with final vertex positions.

Supports multiple face archetypes:
- human: Traditional humanoid face
- geometric: Angular, crystalline faces
- abstract: Flowing, asymmetric artistic forms
- robotic: Mechanical, circuit-like patterns
- ethereal: Soft, flowing translucent forms
- alien: Non-human proportions
- crystalline: Faceted gem-like structures
- void: Minimalist stark faces
"""

import random
from typing import Optional, Dict, Any, List
from modules.avatar.face_schema import (
    FaceVertex,
    FaceDefinition,
    validate_face_definition as _validate_face_definition,
)
from modules.avatar.components.eye_component import EyeComponent
from modules.avatar.components.mouth_component import MouthComponent
from modules.avatar.components.nose_component import NoseComponent
from modules.avatar.components.head_component import HeadComponent
from modules.avatar.components.eyebrow_component import EyebrowComponent
from modules.avatar.components.hair_component import HairComponent
from modules.avatar.components.ear_component import EarComponent
from modules.avatar.components.glasses_component import GlassesComponent
from modules.avatar.components.facial_hair_component import FacialHairComponent
from modules.avatar.components.marking_component import MarkingComponent
from modules.avatar.components.component_composer import compose_face
from modules.avatar.archetypes import (
    FaceArchetype,
    ArchetypeConfig,
    get_archetype_config,
    get_available_archetypes,
)


# Detail level configurations
DETAIL_LEVELS = {
    "low": {
        "eye_points": 16,
        "hair_segments": 28,
        "head_segments": 24,
        "mouth_segments": 12,
        "brow_points": 8,
        "ear_points": 12,
        "marking_points": 5,
    },
    "medium": {
        "eye_points": 24,
        "hair_segments": 48,
        "head_segments": 32,
        "mouth_segments": 16,
        "brow_points": 12,
        "ear_points": 16,
        "marking_points": 6,
    },
    "high": {
        "eye_points": 40,
        "hair_segments": 84,
        "head_segments": 56,
        "mouth_segments": 28,
        "brow_points": 18,
        "ear_points": 22,
        "marking_points": 8,
    },
    "ultra": {
        "eye_points": 64,
        "hair_segments": 128,
        "head_segments": 96,
        "mouth_segments": 48,
        "brow_points": 24,
        "ear_points": 32,
        "marking_points": 12,
    },
}


def _coerce_detail_level(value: Any) -> str:
    v = str(value or "").strip().lower()
    if v in DETAIL_LEVELS:
        return v
    return "medium"


def _coerce_archetype(value: Any) -> str:
    v = str(value or "").strip().lower()
    try:
        return FaceArchetype(v).value
    except ValueError:
        return FaceArchetype.HUMAN.value


def generate_component_face(seed: int, wireframe_config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Generate a component-based face as a plain dict
    matching the existing FaceDefinition JSON structure.

    Args:
        seed: Seed for reproducible generation
        wireframe_config: Optional dict of generator controls:
          - detail_level: 'low' | 'medium' | 'high' | 'ultra'
          - archetype: 'human' | 'geometric' | 'abstract' | 'robotic' | 'ethereal' | 'alien' | 'crystalline' | 'void'
          - features: { hair, ears, glasses, facial_hair, markings } booleans
          - selections: { eye_style, mouth_style, ... } style overrides

    Returns:
        Dict with vertices, edges, and optional metadata
    """
    wireframe_config = wireframe_config or {}
    detail_level = _coerce_detail_level(wireframe_config.get("detail_level"))
    archetype_name = _coerce_archetype(wireframe_config.get("archetype"))
    archetype_config = get_archetype_config(archetype_name)

    features = wireframe_config.get("features") or {}
    if not isinstance(features, dict):
        features = {}

    selections = wireframe_config.get("selections") or {}
    if not isinstance(selections, dict):
        selections = {}

    def sel(name: str) -> Any:
        v = selections.get(name)
        if isinstance(v, str) and v.strip().lower() in ("auto", "random", ""):
            return None
        return v

    def enabled(name: str, default: bool) -> bool:
        val = features.get(name, default)
        return bool(val)

    # Get detail level configuration
    detail_config = DETAIL_LEVELS.get(detail_level, DETAIL_LEVELS["medium"])
    eye_points = detail_config["eye_points"]
    hair_segments = detail_config["hair_segments"]
    head_segments = detail_config["head_segments"]
    mouth_segments = detail_config["mouth_segments"]
    brow_points = detail_config["brow_points"]
    ear_points = detail_config["ear_points"]
    marking_points = detail_config["marking_points"]

    # Apply archetype scaling
    eye_points = int(eye_points * archetype_config.eye_scale)
    mouth_segments = int(mouth_segments * archetype_config.mouth_scale)
    brow_points = int(brow_points * archetype_config.brow_scale)

    # Determine head shape from archetype
    head_shape = archetype_config.head_shape
    head_jitter = archetype_config.vertex_jitter
    head_inner_detail = archetype_config.edge_style in ("angular", "segmented") or "facet" in archetype_config.extra_features

    # Determine if nose should be included based on archetype
    include_nose = archetype_config.nose_style != "none"

    # Define components: (component_instance, anchor_name, scale_factor)
    components = []

    # Head component with archetype-specific shape
    components.append((
        HeadComponent(
            segments=head_segments,
            base_width=0.9 * archetype_config.head_width_scale,
            base_height=1.2 * archetype_config.head_height_scale,
            shape=head_shape,
            vertex_jitter=head_jitter,
            inner_detail=head_inner_detail,
        ),
        "head_center",
        1.2
    ))

    # Eyes - apply archetype scaling
    eye_style = sel("eye_style")
    if archetype_name in ("geometric", "crystalline"):
        eye_style = eye_style or "complex"  # More angular eyes for geometric types
    elif archetype_name == "void":
        eye_style = eye_style or "simple"  # Minimal eyes for void
    elif archetype_name == "alien":
        eye_style = eye_style or "varied"  # Unusual eye shapes for alien

    components.append((
        EyeComponent("left", points=eye_points, style=eye_style),
        "eye_left",
        archetype_config.eye_scale
    ))
    components.append((
        EyeComponent("right", points=eye_points, style=eye_style),
        "eye_right",
        archetype_config.eye_scale
    ))

    # Mouth - apply archetype scaling
    mouth_style = sel("mouth_style")
    if archetype_name == "void":
        mouth_style = mouth_style or "simple"
    elif archetype_name in ("robotic", "geometric"):
        mouth_style = mouth_style or "complex"

    components.append((
        MouthComponent(segments=mouth_segments, style=mouth_style),
        "mouth_center",
        archetype_config.mouth_scale
    ))

    # Nose - optional based on archetype
    if include_nose:
        components.append((NoseComponent(), "nose_base", archetype_config.nose_scale))

    # Eyebrows - apply archetype scaling
    if archetype_config.brow_scale > 0.3:  # Skip if very minimal
        components.append((EyebrowComponent("left", points=brow_points), "brow_left", archetype_config.brow_scale))
        components.append((EyebrowComponent("right", points=brow_points), "brow_right", archetype_config.brow_scale))

    # Optional features based on archetype defaults
    # Hair - default depends on archetype
    hair_default = archetype_name not in ("robotic", "void", "crystalline")
    if enabled("hair", hair_default):
        hair_style = sel("hair_style")
        if archetype_name == "ethereal":
            hair_style = hair_style or "complex"  # Flowing hair for ethereal
        components.append((HairComponent(segments=hair_segments, style=hair_style), "hair_top", 1.0))

    # Ears - default depends on archetype
    ears_default = archetype_name not in ("void", "crystalline", "geometric")
    if enabled("ears", ears_default):
        components.append((EarComponent("left", points=ear_points), "ear_left", 1.0))
        components.append((EarComponent("right", points=ear_points), "ear_right", 1.0))

    # Glasses - more common for robotic
    glasses_default = detail_level in ("high", "ultra") or archetype_name == "robotic"
    if enabled("glasses", glasses_default):
        glasses_points = 24 if detail_level == "ultra" else (18 if detail_level != "low" else 14)
        components.append((
            GlassesComponent(points=glasses_points, frame_style=sel("glasses_style")),
            "glasses_center",
            1.0
        ))

    # Facial hair - less common for non-human archetypes
    facial_hair_default = detail_level != "low" and archetype_name == "human"
    if enabled("facial_hair", facial_hair_default):
        fh_points = 26 if detail_level in ("high", "ultra") else 18
        components.append((
            FacialHairComponent(points=fh_points, style=sel("facial_hair_style")),
            "mouth_center",
            1.0
        ))

    # Markings - more common for some archetypes
    markings_default = detail_level in ("high", "ultra") or archetype_name in ("alien", "abstract", "robotic")
    if enabled("markings", markings_default):
        components.append((
            MarkingComponent(points=marking_points, kind=sel("marking_kind")),
            "marking_center",
            1.0
        ))

    face_def = compose_face(components, seed=seed)

    # Convert to dict format matching existing FaceDefinition structure
    return {
        "vertices": [
            {
                "name": v.name,
                "base": [v.x, v.y, v.z],
                "noise": [0.0, 0.0, 0.0],
                "position": [v.x, v.y, v.z]
            }
            for v in face_def.vertices
        ],
        "edges": [
            [a, b] for (a, b) in face_def.edges
        ],
        "identity_seed": seed,
        "metadata": {
            **(face_def.metadata or {}),
            "wireframe": {
                "detail_level": detail_level,
                "archetype": archetype_name,
                "archetype_config": {
                    "head_shape": archetype_config.head_shape,
                    "symmetry": archetype_config.symmetry,
                    "edge_style": archetype_config.edge_style,
                    "extra_features": archetype_config.extra_features,
                },
                "features": {
                    "hair": enabled("hair", hair_default),
                    "ears": enabled("ears", ears_default),
                    "glasses": enabled("glasses", glasses_default),
                    "facial_hair": enabled("facial_hair", facial_hair_default),
                    "markings": enabled("markings", markings_default),
                },
                "selections": {
                    "eye_style": sel("eye_style") or "auto",
                    "mouth_style": sel("mouth_style") or "auto",
                    "hair_style": sel("hair_style") or "auto",
                    "glasses_style": sel("glasses_style") or "auto",
                    "facial_hair_style": sel("facial_hair_style") or "auto",
                    "marking_kind": sel("marking_kind") or "auto",
                },
                "style": {
                    "suggested_primary_color": archetype_config.suggested_primary_color,
                    "suggested_glow_color": archetype_config.suggested_glow_color,
                    "suggested_glow_intensity": archetype_config.suggested_glow_intensity,
                    "line_style": archetype_config.line_style,
                    "idle_animation": archetype_config.idle_animation,
                    "audio_reactivity": archetype_config.audio_reactivity,
                },
                "generator_version": "v3",
            },
        },
    }


def generate_random_face(seed: Optional[int] = None, wireframe_config: Optional[Dict[str, Any]] = None) -> FaceDefinition:
    """
    Generate a procedural wireframe face with identity noise.
    
    Uses component-based generation for new faces.
    Falls back to base_face.json for backward compatibility if needed.
    
    Args:
        seed: Optional seed for reproducible generation. If None, uses random seed.
        
    Returns:
        FaceDefinition: Complete face definition with randomized vertex positions
    """
    # Generate seed if not provided
    if seed is None:
        seed = random.randint(0, 2**31 - 1)
    
    # Use component-based generation
    face_dict = generate_component_face(seed, wireframe_config=wireframe_config)
    
    # Convert to FaceDefinition dataclass
    vertices = [
        FaceVertex(
            name=v["name"],
            base=tuple(v["base"]),
            noise=tuple(v["noise"]),
            position=tuple(v["position"])
        )
        for v in face_dict["vertices"]
    ]
    
    edges = [tuple(edge) for edge in face_dict["edges"]]
    
    return FaceDefinition(
        vertices=vertices,
        edges=edges,
        identity_seed=seed,
        metadata=face_dict.get("metadata") if isinstance(face_dict.get("metadata"), dict) else None
    )


def validate_face_definition(face_dict: dict) -> FaceDefinition:
    """
    Validate a face definition dictionary against the JSON schema.
    
    Args:
        face_dict: Dictionary containing face definition
        
    Returns:
        FaceDefinition: Validated and typed face definition
        
    Raises:
        jsonschema.ValidationError: If validation fails
        ValueError: If face_dict is invalid
    """
    return _validate_face_definition(face_dict)

