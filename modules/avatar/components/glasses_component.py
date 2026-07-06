"""
Glasses Component

Generates simple wireframe glasses (frames + bridge).
Kept subtle so randomization doesn't create goofy/unusable results.
"""

from __future__ import annotations

from math import cos, sin, pi
from typing import List, Tuple

from .base_component import FaceComponent, FaceVertex, AnchorInstance, RNG


class GlassesComponent(FaceComponent):
    """Generates glasses around the eye region using a single center anchor."""

    def __init__(
        self,
        points: int = 18,
        lens_width: float = 0.18,
        lens_height: float = 0.12,
        eye_spacing: float = 0.34,
        # Optional fine-tune when anchoring at eye line
        y_offset: float = 0.0,
        frame_style: str | None = None,  # 'round' | 'square' | 'aviator' | None
    ) -> None:
        if frame_style is not None and frame_style not in ("round", "square", "aviator"):
            frame_style = None
        self.points = points
        self.lens_width = lens_width
        self.lens_height = lens_height
        self.eye_spacing = eye_spacing
        self.y_offset = y_offset
        self.frame_style = frame_style

    def get_name(self) -> str:
        return "glasses"

    def generate_vertices(
        self,
        anchor: AnchorInstance,
        scale: float,
        rng: RNG,
        style_seed: int | None = None,
    ) -> List[FaceVertex]:
        # Anchor should be glasses/eye-line centered (derived from nose+eyes).
        cx, cy0, cz = anchor.position
        cy = cy0 + (self.y_offset * scale)
        vertices: List[FaceVertex] = []

        # Frame style
        frame_style = self.frame_style or rng.choice(["round", "square", "aviator"])
        w = self.lens_width * scale * rng.uniform(0.9, 1.2)
        h = self.lens_height * scale * rng.uniform(0.85, 1.25)
        # Spacing is derived from nose anchor; keep it conservative so it doesn't float off-face.
        spacing = self.eye_spacing * scale * rng.uniform(0.92, 1.05)

        def lens(center_x: float, side: str) -> None:
            for i in range(self.points):
                t = (2 * pi * i) / self.points
                # Shape tweaks by style
                if frame_style == "square":
                    # Squarish: exaggerate near cardinal directions
                    fx = cos(t)
                    fy = sin(t)
                    sx = (abs(fx) ** 0.4) * (1 if fx >= 0 else -1)
                    sy = (abs(fy) ** 0.4) * (1 if fy >= 0 else -1)
                    x = center_x + sx * w
                    y = cy + sy * h
                elif frame_style == "aviator":
                    # Slightly wider top
                    top_bias = 1.0 + max(0.0, sin(t)) * 0.25
                    x = center_x + cos(t) * w * 1.05
                    y = cy + sin(t) * h * top_bias
                else:
                    # Round
                    x = center_x + cos(t) * w
                    y = cy + sin(t) * h
                vertices.append(FaceVertex(name=f"glasses_{side}_{i}", x=x, y=y, z=cz))

        # Left and right lenses
        lens(cx - spacing / 2, "left")
        lens(cx + spacing / 2, "right")

        # Bridge (3-point gentle curve) centered on the nose bridge.
        bridge_y = cy + h * rng.uniform(0.05, 0.18)
        for i in range(3):
            t = i / 2.0
            x = (cx - spacing / 6) * (1 - t) + (cx + spacing / 6) * t
            y = bridge_y + sin(t * pi) * (h * 0.15)
            vertices.append(FaceVertex(name=f"glasses_bridge_{i}", x=x, y=y, z=cz))

        return vertices

    def generate_edges(self, vertices: List[FaceVertex]) -> List[Tuple[str, str]]:
        edges: List[Tuple[str, str]] = []

        for side in ("left", "right"):
            lens = [v for v in vertices if v.name.startswith(f"glasses_{side}_")]
            lens.sort(key=lambda v: int(v.name.split("_")[-1]))
            for i in range(len(lens)):
                edges.append((lens[i].name, lens[(i + 1) % len(lens)].name))

        bridge = [v for v in vertices if v.name.startswith("glasses_bridge_")]
        bridge.sort(key=lambda v: int(v.name.split("_")[-1]))
        for a, b in zip(bridge, bridge[1:]):
            edges.append((a.name, b.name))

        # Connect bridge ends to inner lens points:
        # - left lens inner = angle 0 => index 0
        # - right lens inner = angle pi => index points//2
        left_inner = next((v for v in vertices if v.name == "glasses_left_0"), None)
        right_inner = next((v for v in vertices if v.name == f"glasses_right_{self.points // 2}"), None)
        if bridge and left_inner:
            edges.append((bridge[0].name, left_inner.name))
        if bridge and right_inner:
            edges.append((bridge[-1].name, right_inner.name))

        return edges

