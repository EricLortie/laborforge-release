"""
Marking Component

Generates subtle facial markings (scar / beauty mark / cheek line).
"""

from __future__ import annotations

from typing import List, Tuple

from .base_component import FaceComponent, FaceVertex, AnchorInstance, RNG


class MarkingComponent(FaceComponent):
    """Generates one small marking as a short polyline."""

    def __init__(self, points: int = 6, kind: str | None = None) -> None:
        if kind is not None and kind not in ("none", "scar", "cheek_line", "beauty_mark"):
            kind = None
        self.points = points
        self.kind = kind

    def get_name(self) -> str:
        return "marking"

    def generate_vertices(
        self,
        anchor: AnchorInstance,
        scale: float,
        rng: RNG,
        style_seed: int | None = None,
    ) -> List[FaceVertex]:
        cx, cy, cz = anchor.position
        vertices: List[FaceVertex] = []

        kind = self.kind or rng.choice(["none", "scar", "cheek_line", "beauty_mark"])
        if kind == "none":
            return vertices

        # Keep these very subtle
        length = 0.18 * scale * rng.uniform(0.6, 1.1)
        dx = rng.uniform(-0.10, 0.10) * scale
        dy = rng.uniform(-0.10, 0.10) * scale

        if kind == "beauty_mark":
            # Tiny triangle dot
            for i in range(3):
                px = cx + dx + rng.uniform(-0.01, 0.01)
                py = cy + dy + rng.uniform(-0.01, 0.01)
                vertices.append(FaceVertex(name=f"marking_dot_{i}", x=px, y=py, z=cz))
            return vertices

        # A short polyline
        for i in range(self.points):
            t = i / (self.points - 1) if self.points > 1 else 0.0
            x = (cx + dx) + (t - 0.5) * length
            # gentle curvature
            y = (cy + dy) + (t - 0.5) * (length * 0.15) * rng.uniform(-1.0, 1.0)
            vertices.append(FaceVertex(name=f"marking_{kind}_{i}", x=x, y=y, z=cz))

        return vertices

    def generate_edges(self, vertices: List[FaceVertex]) -> List[Tuple[str, str]]:
        edges: List[Tuple[str, str]] = []
        if not vertices:
            return edges

        # Connect sequentially
        for a, b in zip(vertices, vertices[1:]):
            edges.append((a.name, b.name))

        # If it's a dot triangle, close it
        if len(vertices) == 3 and vertices[0].name.startswith("marking_dot_"):
            edges.append((vertices[2].name, vertices[0].name))

        return edges

