"""
Facial Hair Component

Generates subtle mustache / beard outlines.
"""

from __future__ import annotations

from math import sin, pi
from typing import List, Tuple

from .base_component import FaceComponent, FaceVertex, AnchorInstance, RNG


class FacialHairComponent(FaceComponent):
    """Generates facial hair around the mouth/chin region."""

    def __init__(
        self,
        points: int = 20,
        width: float = 0.42,
        height: float = 0.28,
        style: str | None = None,  # 'none' | 'mustache' | 'goatee' | 'beard' | None
    ) -> None:
        if style is not None and style not in ("none", "mustache", "goatee", "beard"):
            style = None
        self.points = points
        self.width = width
        self.height = height
        self.style = style

    def get_name(self) -> str:
        return "facial_hair"

    def generate_vertices(
        self,
        anchor: AnchorInstance,
        scale: float,
        rng: RNG,
        style_seed: int | None = None,
    ) -> List[FaceVertex]:
        cx, cy, cz = anchor.position
        vertices: List[FaceVertex] = []

        # If the feature is enabled (component included), "auto" should never mean "none".
        # Only explicit selection of "none" should remove facial hair.
        style = self.style or rng.choice(["mustache", "goatee", "beard"])
        if style == "none":
            return vertices

        w = self.width * scale * rng.uniform(0.85, 1.15)
        h = self.height * scale * rng.uniform(0.85, 1.20)

        # Anchor is mouth-centered; place mustache slightly above mouth and beard below.
        # Mustache: light curve (two short arcs) so it reads without clutter.
        if style in ("mustache", "beard"):
            pts = max(8, self.points // 3)
            base_y = cy + h * 0.12
            for side in ("left", "right"):
                side_bias = -1.0 if side == "left" else 1.0
                for i in range(pts):
                    t = i / (pts - 1) if pts > 1 else 0.0
                    x = cx + side_bias * (w * (0.08 + 0.42 * t))
                    # very slight upward curve near center
                    y = base_y + sin(t * pi) * (h * 0.06)
                    vertices.append(FaceVertex(name=f"facial_hair_mustache_{side}_{i}", x=x, y=y, z=cz))

        # Goatee / beard: a clean jaw-contour plus a few short strokes for texture.
        # Keeps a coherent "beard shape" instead of looking like a fence.
        if style in ("goatee", "beard"):
            contour_pts = max(12, min(22, self.points))
            spread = w * (0.85 if style == "beard" else 0.55)
            chin_depth = h * (0.78 if style == "beard" else 0.58)
            side_depth = h * (0.42 if style == "beard" else 0.32)

            # Jaw/cheek contour (left -> right). Lowest at center (chin).
            for i in range(contour_pts):
                t = i / (contour_pts - 1) if contour_pts > 1 else 0.5
                u = (t - 0.5) * 2.0  # -1..1
                center_weight = 1.0 - min(1.0, abs(u)) ** 0.8
                depth = side_depth + center_weight * (chin_depth - side_depth)
                x = cx + u * spread + rng.uniform(-0.008, 0.008) * scale
                y = cy - depth + rng.uniform(-0.006, 0.006) * scale
                vertices.append(FaceVertex(name=f"facial_hair_jaw_{i}", x=x, y=y, z=cz))

            # Texture strokes (few, short, curved slightly) above contour
            stroke_count = 5 if style == "goatee" else 8
            for i in range(stroke_count):
                t = (i + 1) / (stroke_count + 1)
                u = (t - 0.5) * 2.0
                # Prefer center; fewer side strokes
                if style == "goatee":
                    u *= 0.55
                else:
                    u *= 0.75
                x = cx + u * spread + rng.uniform(-0.01, 0.01) * scale
                # Find a local baseline between mouth and jaw contour
                y_base = cy - (side_depth * 0.15 + (chin_depth * 0.55) * (1.0 - min(1.0, abs(u)) ** 0.9))
                length = h * (0.18 if style == "goatee" else 0.24) * rng.uniform(0.85, 1.15)
                # Two-point stroke with a tiny bend
                vertices.append(FaceVertex(name=f"facial_hair_stroke_{i}_0", x=x, y=y_base, z=cz))
                vertices.append(FaceVertex(name=f"facial_hair_stroke_{i}_1", x=x + rng.uniform(-0.01, 0.01) * scale, y=y_base - length, z=cz))

        return vertices

    def generate_edges(self, vertices: List[FaceVertex]) -> List[Tuple[str, str]]:
        edges: List[Tuple[str, str]] = []

        for side in ("left", "right"):
            ms = [v for v in vertices if v.name.startswith(f"facial_hair_mustache_{side}_")]
            ms.sort(key=lambda v: int(v.name.split("_")[-1]))
            for a, b in zip(ms, ms[1:]):
                edges.append((a.name, b.name))

        jaw = [v for v in vertices if v.name.startswith("facial_hair_jaw_")]
        jaw.sort(key=lambda v: int(v.name.split("_")[-1]))
        for a, b in zip(jaw, jaw[1:]):
            edges.append((a.name, b.name))

        stroke_starts = [v for v in vertices if v.name.endswith("_0") and v.name.startswith("facial_hair_stroke_")]
        for v0 in stroke_starts:
            v1_name = v0.name[:-1] + "1"
            v1 = next((v for v in vertices if v.name == v1_name), None)
            if v1:
                edges.append((v0.name, v1.name))

        return edges

