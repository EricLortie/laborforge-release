"""
Eyebrow Component

Generates eyebrow curves (left/right, mirrored).
"""

from __future__ import annotations

from typing import List, Tuple

from .base_component import FaceComponent, FaceVertex, AnchorInstance, RNG


class EyebrowComponent(FaceComponent):
    """Generates eyebrow curves."""
    
    def __init__(
        self,
        side: str,              # "left" or "right"
        points: int = 12,  # Doubled for smoother eyebrow curve
        base_length: float = 0.25,
        arch: float = 0.1,
    ) -> None:
        assert side in ("left", "right")
        self.side = side
        self.points = points
        self.base_length = base_length
        self.arch = arch
    
    def get_name(self) -> str:
        return f"brow_{self.side}"
    
    def generate_vertices(
        self,
        anchor: AnchorInstance,
        scale: float,
        rng: RNG,
        style_seed: int | None = None,
    ) -> List[FaceVertex]:
        cx, cy, cz = anchor.position
        length = self.base_length * scale
        vertices: List[FaceVertex] = []
        
        # Generate eyebrow as a curved line
        for i in range(self.points):
            t = i / (self.points - 1) if self.points > 1 else 0.0  # 0..1
            
            # Horizontal position (left to right for left brow, right to left for right brow)
            if self.side == "left":
                x = cx - length * (1 - t)
            else:
                x = cx + length * (1 - t)
            
            # Arch: quadratic curve
            y = cy + self.arch * scale * (1 - (2 * t - 1) ** 2)
            
            name = f"brow_{self.side}_{i}"
            vertices.append(FaceVertex(name=name, x=x, y=y, z=cz))
        
        return vertices
    
    def generate_edges(
        self,
        vertices: List[FaceVertex],
    ) -> List[Tuple[str, str]]:
        edges: List[Tuple[str, str]] = []
        
        # Sort by index
        sorted_vertices = sorted(vertices, key=lambda v: int(v.name.split("_")[-1]))
        
        # Connect in a line
        for i in range(len(sorted_vertices) - 1):
            a = sorted_vertices[i].name
            b = sorted_vertices[i + 1].name
            edges.append((a, b))
        
        return edges

