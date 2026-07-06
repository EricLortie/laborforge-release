"""
Nose Component

Generates nose structure (bridge, tip, nostrils).
"""

from __future__ import annotations

from typing import List, Tuple

from .base_component import FaceComponent, FaceVertex, AnchorInstance, RNG


class NoseComponent(FaceComponent):
    """Generates nose structure."""
    
    def __init__(
        self,
        base_width: float = 0.15,
        base_height: float = 0.3,
        bridge_points: int = 6,  # Doubled for smoother bridge curve
    ) -> None:
        self.base_width = base_width
        self.base_height = base_height
        self.bridge_points = bridge_points
    
    def get_name(self) -> str:
        return "nose"
    
    def generate_vertices(
        self,
        anchor: AnchorInstance,
        scale: float,
        rng: RNG,
        style_seed: int | None = None,
    ) -> List[FaceVertex]:
        cx, cy, cz = anchor.position
        width = self.base_width * scale
        height = self.base_height * scale
        vertices: List[FaceVertex] = []
        
        # Nose bridge points (more detail)
        for i in range(self.bridge_points):
            t = i / (self.bridge_points - 1) if self.bridge_points > 1 else 0.0
            y = cy + height * (0.5 - t * 0.3)  # From top to middle
            x = cx
            name = f"nose_bridge_{i}"
            vertices.append(FaceVertex(name=name, x=x, y=y, z=cz))
        
        # Nose tip
        vertices.append(FaceVertex(
            name="nose_tip",
            x=cx,
            y=cy,
            z=cz
        ))
        
        # Nostrils (left and right) with additional points
        nostril_offset = width * 0.5
        nostril_y = cy - height * 0.2
        
        # Left nostril points
        for i in range(2):
            t = i / 1.0 if i > 0 else 0.0
            x = cx - nostril_offset * (1 - t * 0.3)
            y = nostril_y + (t - 0.5) * height * 0.1
            name = f"nose_left_{i}"
            vertices.append(FaceVertex(name=name, x=x, y=y, z=cz))
        
        # Right nostril points
        for i in range(2):
            t = i / 1.0 if i > 0 else 0.0
            x = cx + nostril_offset * (1 - t * 0.3)
            y = nostril_y + (t - 0.5) * height * 0.1
            name = f"nose_right_{i}"
            vertices.append(FaceVertex(name=name, x=x, y=y, z=cz))
        
        return vertices
    
    def generate_edges(
        self,
        vertices: List[FaceVertex],
    ) -> List[Tuple[str, str]]:
        edges: List[Tuple[str, str]] = []
        
        bridge = [v for v in vertices if v.name.startswith("nose_bridge_")]
        left_nostril = [v for v in vertices if v.name.startswith("nose_left_")]
        right_nostril = [v for v in vertices if v.name.startswith("nose_right_")]
        
        # Sort by index
        bridge.sort(key=lambda v: int(v.name.split("_")[-1]))
        left_nostril.sort(key=lambda v: int(v.name.split("_")[-1]))
        right_nostril.sort(key=lambda v: int(v.name.split("_")[-1]))
        
        # Connect bridge points
        for a, b in zip(bridge, bridge[1:]):
            edges.append((a.name, b.name))
        
        # Bridge to tip
        if bridge:
            edges.append((bridge[-1].name, "nose_tip"))
        
        # Tip to nostrils
        if left_nostril:
            edges.append(("nose_tip", left_nostril[0].name))
        if right_nostril:
            edges.append(("nose_tip", right_nostril[0].name))
        
        # Connect nostril points
        for a, b in zip(left_nostril, left_nostril[1:]):
            edges.append((a.name, b.name))
        for a, b in zip(right_nostril, right_nostril[1:]):
            edges.append((a.name, b.name))
        
        # Connect nostrils at bottom
        if left_nostril and right_nostril:
            edges.append((left_nostril[-1].name, right_nostril[-1].name))
        
        return edges

