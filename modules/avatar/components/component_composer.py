"""
Component Composer

Composes a full face from components into a unified face definition.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple, Sequence

import random

from .base_component import FaceComponent, FaceVertex, AnchorInstance, RNG
from ..anchor_points import generate_anchor_instances


@dataclass
class FaceDefinition:
    """Composed face definition with vertices, edges, and metadata."""
    vertices: List[FaceVertex]
    edges: List[Tuple[str, str]]
    metadata: dict | None = None


def compose_face(
    components: Sequence[tuple[FaceComponent, str, float]],  # (component, anchor_name, scale)
    seed: int,
) -> FaceDefinition:
    """
    Compose a full face from components.
    
    `components` is a sequence of:
      (component_instance, anchor_name, scale_factor)
    """
    rng = random.Random(seed)
    anchors = generate_anchor_instances(rng)
    
    all_vertices: List[FaceVertex] = []
    all_edges: List[Tuple[str, str]] = []
    
    # For debugging: which vertex came from which component
    component_map: dict[str, str] = {}
    
    # Generate a style seed for eyes (same for both left and right)
    eye_style_seed = seed + 1000  # Offset to ensure deterministic but separate from main seed
    # Generate a style seed for ears (same for both left and right)
    ear_style_seed = seed + 2000  # Offset to ensure deterministic but separate from main seed
    
    for comp, anchor_name, scale in components:
        anchor = anchors[anchor_name]
        
        # Use style_seed for eyes to ensure matching styles
        if comp.get_name() in ("eye_left", "eye_right"):
            comp_vertices = comp.generate_vertices(anchor=anchor, scale=scale, rng=rng, style_seed=eye_style_seed)
        elif comp.get_name() in ("ear_left", "ear_right"):
            comp_vertices = comp.generate_vertices(anchor=anchor, scale=scale, rng=rng, style_seed=ear_style_seed)
        else:
            comp_vertices = comp.generate_vertices(anchor=anchor, scale=scale, rng=rng, style_seed=None)
        
        # Mirror right eye x-coordinates to ensure symmetry
        if comp.get_name() == "eye_right":
            # Mirror vertices relative to the anchor position
            # Left eye vertices are relative to anchor at (-0.35, ...)
            # Right eye vertices should be mirrored relative to anchor at (0.35, ...)
            # So: if left eye has vertex at (cx + offset), right should have (cx - offset)
            anchor_x = anchor.position[0]
            for v in comp_vertices:
                # Mirror x-coordinate relative to anchor
                # If vertex is at anchor_x + offset, make it anchor_x - offset
                offset = v.x - anchor_x
                v.x = anchor_x - offset
        # Mirror right ear x-coordinates to ensure symmetry
        if comp.get_name() == "ear_right":
            anchor_x = anchor.position[0]
            for v in comp_vertices:
                offset = v.x - anchor_x
                v.x = anchor_x - offset
        
        comp_edges = comp.generate_edges(comp_vertices)
        
        # Track metadata
        for v in comp_vertices:
            component_map[v.name] = comp.get_name()
        
        all_vertices.extend(comp_vertices)
        all_edges.extend(comp_edges)
    
    # TODO: if you want inter-component edges (e.g., nose ↔ brows),
    # add a small strategy here, or let a separate "linker" do it.
    
    metadata = {
        "seed": seed,
        "anchors": {name: a.position for name, a in anchors.items()},
        "components": component_map,
    }
    
    return FaceDefinition(vertices=all_vertices, edges=all_edges, metadata=metadata)

