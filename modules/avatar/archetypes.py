"""
Face Archetypes

Defines different face archetype configurations that go beyond simple human faces.
Each archetype has unique geometry patterns, proportions, and visual characteristics.

Archetypes:
- human: Traditional humanoid face with natural proportions
- geometric: Angular, crystalline faces with sharp edges and symmetric patterns
- abstract: Flowing, asymmetric, artistic forms with unconventional features
- robotic: Mechanical, circuit-like patterns with precise angles
- ethereal: Soft, flowing, translucent-feeling forms with gentle curves
- alien: Non-human proportions with unusual feature placement and shapes
- crystalline: Faceted gem-like structures with refractive geometry
- void: Minimalist, stark faces with hollow/negative space features
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
from enum import Enum


class FaceArchetype(str, Enum):
    """Available face archetypes."""
    HUMAN = "human"
    GEOMETRIC = "geometric"
    ABSTRACT = "abstract"
    ROBOTIC = "robotic"
    ETHEREAL = "ethereal"
    ALIEN = "alien"
    CRYSTALLINE = "crystalline"
    VOID = "void"


@dataclass
class ArchetypeConfig:
    """Configuration for a face archetype."""

    # Basic proportions (relative to standard human)
    head_width_scale: float = 1.0
    head_height_scale: float = 1.0
    head_shape: str = "ellipse"  # ellipse, diamond, hexagon, octagon, organic, angular

    # Feature positioning (normalized -1 to 1)
    eye_y_position: float = 0.25
    eye_x_spread: float = 0.35
    eye_scale: float = 1.0
    eye_count: int = 2  # Allow non-standard eye counts

    mouth_y_position: float = -0.3
    mouth_scale: float = 1.0

    nose_scale: float = 1.0
    nose_style: str = "standard"  # standard, minimal, none, angular, flowing

    brow_y_offset: float = 0.15
    brow_scale: float = 1.0

    # Archetype-specific features
    extra_features: List[str] = field(default_factory=list)
    # e.g., ["antennae", "third_eye", "mandibles", "circuits", "crystals"]

    # Geometry style
    vertex_jitter: float = 0.03  # Amount of random vertex displacement
    edge_style: str = "smooth"  # smooth, angular, jagged, flowing, segmented
    symmetry: str = "bilateral"  # bilateral, radial, asymmetric

    # Visual style hints (for frontend)
    suggested_primary_color: str = "#00ff00"
    suggested_glow_color: str = "#00ff88"
    suggested_glow_intensity: float = 0.35
    line_style: str = "solid"  # solid, dashed, dotted, pulse

    # Animation hints
    idle_animation: str = "subtle"  # none, subtle, breathing, pulsing, glitching
    audio_reactivity: str = "standard"  # none, minimal, standard, intense, chaotic


# Predefined archetype configurations
ARCHETYPE_CONFIGS: Dict[FaceArchetype, ArchetypeConfig] = {
    FaceArchetype.HUMAN: ArchetypeConfig(
        head_shape="ellipse",
        vertex_jitter=0.03,
        edge_style="smooth",
        suggested_primary_color="#00ff00",
        suggested_glow_color="#00ff88",
        idle_animation="subtle",
    ),

    FaceArchetype.GEOMETRIC: ArchetypeConfig(
        head_shape="hexagon",
        head_width_scale=1.1,
        eye_scale=0.9,
        mouth_scale=0.85,
        nose_style="angular",
        vertex_jitter=0.0,  # No jitter - precise geometry
        edge_style="angular",
        extra_features=["facet_lines", "inner_geometry"],
        suggested_primary_color="#00ffff",
        suggested_glow_color="#0088ff",
        suggested_glow_intensity=0.5,
        line_style="solid",
        idle_animation="pulsing",
        audio_reactivity="minimal",
    ),

    FaceArchetype.ABSTRACT: ArchetypeConfig(
        head_shape="organic",
        head_width_scale=1.2,
        head_height_scale=1.1,
        eye_y_position=0.3,
        eye_x_spread=0.4,
        eye_scale=1.2,
        mouth_y_position=-0.25,
        mouth_scale=1.1,
        nose_style="flowing",
        vertex_jitter=0.08,  # High jitter for organic feel
        edge_style="flowing",
        symmetry="asymmetric",
        extra_features=["flow_lines", "spiral_accents"],
        suggested_primary_color="#ff00ff",
        suggested_glow_color="#ff88ff",
        suggested_glow_intensity=0.4,
        idle_animation="breathing",
        audio_reactivity="intense",
    ),

    FaceArchetype.ROBOTIC: ArchetypeConfig(
        head_shape="octagon",
        head_width_scale=1.05,
        eye_scale=0.85,
        eye_count=2,
        mouth_scale=0.7,
        mouth_y_position=-0.35,
        nose_style="minimal",
        brow_scale=0.8,
        vertex_jitter=0.0,
        edge_style="segmented",
        extra_features=["circuit_lines", "panel_seams", "sensor_dots"],
        suggested_primary_color="#00ff88",
        suggested_glow_color="#00ffcc",
        suggested_glow_intensity=0.6,
        line_style="pulse",
        idle_animation="glitching",
        audio_reactivity="standard",
    ),

    FaceArchetype.ETHEREAL: ArchetypeConfig(
        head_shape="organic",
        head_width_scale=0.95,
        head_height_scale=1.15,
        eye_y_position=0.28,
        eye_scale=1.15,
        mouth_scale=0.9,
        nose_style="minimal",
        vertex_jitter=0.05,
        edge_style="flowing",
        extra_features=["aura_rings", "flowing_tendrils"],
        suggested_primary_color="#88ffff",
        suggested_glow_color="#ffffff",
        suggested_glow_intensity=0.7,
        line_style="solid",
        idle_animation="breathing",
        audio_reactivity="minimal",
    ),

    FaceArchetype.ALIEN: ArchetypeConfig(
        head_shape="organic",
        head_width_scale=0.85,
        head_height_scale=1.4,
        eye_y_position=0.35,
        eye_x_spread=0.45,
        eye_scale=1.5,
        eye_count=2,
        mouth_y_position=-0.4,
        mouth_scale=0.6,
        nose_style="none",
        brow_scale=0.5,
        brow_y_offset=0.2,
        vertex_jitter=0.04,
        edge_style="smooth",
        extra_features=["cranial_ridges", "cheek_vents"],
        suggested_primary_color="#88ff00",
        suggested_glow_color="#ccff00",
        suggested_glow_intensity=0.45,
        idle_animation="subtle",
        audio_reactivity="standard",
    ),

    FaceArchetype.CRYSTALLINE: ArchetypeConfig(
        head_shape="diamond",
        head_width_scale=1.0,
        head_height_scale=1.2,
        eye_scale=0.8,
        mouth_scale=0.75,
        nose_style="angular",
        vertex_jitter=0.0,
        edge_style="angular",
        symmetry="radial",
        extra_features=["facets", "refraction_lines", "crystal_clusters"],
        suggested_primary_color="#00ffff",
        suggested_glow_color="#ffffff",
        suggested_glow_intensity=0.8,
        line_style="solid",
        idle_animation="pulsing",
        audio_reactivity="minimal",
    ),

    FaceArchetype.VOID: ArchetypeConfig(
        head_shape="ellipse",
        head_width_scale=1.0,
        head_height_scale=1.0,
        eye_scale=0.7,
        eye_y_position=0.2,
        mouth_scale=0.5,
        nose_style="none",
        brow_scale=0.6,
        vertex_jitter=0.02,
        edge_style="smooth",
        extra_features=["hollow_eyes", "void_mouth", "minimal_features"],
        suggested_primary_color="#ffffff",
        suggested_glow_color="#888888",
        suggested_glow_intensity=0.2,
        line_style="solid",
        idle_animation="none",
        audio_reactivity="minimal",
    ),
}


def get_archetype_config(archetype: str | FaceArchetype) -> ArchetypeConfig:
    """Get configuration for a face archetype."""
    if isinstance(archetype, str):
        try:
            archetype = FaceArchetype(archetype.lower())
        except ValueError:
            archetype = FaceArchetype.HUMAN

    return ARCHETYPE_CONFIGS.get(archetype, ARCHETYPE_CONFIGS[FaceArchetype.HUMAN])


def get_available_archetypes() -> List[Dict[str, Any]]:
    """Get list of available archetypes with their metadata."""
    return [
        {
            "id": arch.value,
            "name": arch.value.replace("_", " ").title(),
            "description": _get_archetype_description(arch),
            "config": {
                "head_shape": ARCHETYPE_CONFIGS[arch].head_shape,
                "symmetry": ARCHETYPE_CONFIGS[arch].symmetry,
                "suggested_colors": {
                    "primary": ARCHETYPE_CONFIGS[arch].suggested_primary_color,
                    "glow": ARCHETYPE_CONFIGS[arch].suggested_glow_color,
                },
                "extra_features": ARCHETYPE_CONFIGS[arch].extra_features,
            },
        }
        for arch in FaceArchetype
    ]


def _get_archetype_description(arch: FaceArchetype) -> str:
    """Get human-readable description for an archetype."""
    descriptions = {
        FaceArchetype.HUMAN: "Traditional humanoid face with natural proportions and features",
        FaceArchetype.GEOMETRIC: "Angular, crystalline face with sharp edges and symmetric patterns",
        FaceArchetype.ABSTRACT: "Flowing, asymmetric artistic form with unconventional features",
        FaceArchetype.ROBOTIC: "Mechanical, circuit-like patterns with precise angles and panel seams",
        FaceArchetype.ETHEREAL: "Soft, flowing translucent form with gentle curves and aura effects",
        FaceArchetype.ALIEN: "Non-human proportions with unusual feature placement and enlarged eyes",
        FaceArchetype.CRYSTALLINE: "Faceted gem-like structure with refractive geometry patterns",
        FaceArchetype.VOID: "Minimalist, stark face with hollow features and negative space",
    }
    return descriptions.get(arch, "Unknown archetype")
