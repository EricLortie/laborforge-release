"""
Ear Component

Generates left/right ears around the given anchor.
Designed to stay subtle and “appropriate” across randomization.
"""

from __future__ import annotations

from math import cos, sin, pi
from typing import List, Tuple

from .base_component import FaceComponent, FaceVertex, AnchorInstance, RNG


class EarComponent(FaceComponent):
    """Generates a simple ear outline with mild internal structure."""

    def __init__(
        self,
        side: str,  # "left" or "right"
        points: int = 16,
        width: float = 0.14,
        height: float = 0.26,
    ) -> None:
        assert side in ("left", "right")
        self.side = side
        self.points = points
        self.width = width
        self.height = height

    def get_name(self) -> str:
        return f"ear_{self.side}"

    def generate_vertices(
        self,
        anchor: AnchorInstance,
        scale: float,
        rng: RNG,
        style_seed: int | None = None,
    ) -> List[FaceVertex]:
        cx, cy, cz = anchor.position
        vertices: List[FaceVertex] = []

        # Shape controls (kept conservative) but with real variation.
        # Use style_seed so left/right share the same archetype (symmetry).
        ear_rng = rng
        if style_seed is not None:
            import random as _random
            ear_rng = _random.Random(style_seed + (0 if self.side == "left" else 1))

        archetype = ear_rng.choice(["oval", "pointed", "round", "attached"])
        w = self.width * scale * ear_rng.uniform(0.80, 1.20)
        h = self.height * scale * ear_rng.uniform(0.80, 1.25)
        tilt = ear_rng.uniform(-0.10, 0.10)

        # Archetype tweaks (subtle; avoids "elf ears" unless mildly pointed)
        top_pinched = archetype == "pointed"
        rounder = archetype == "round"
        attached = archetype == "attached"

        # Outer loop (ellipse-ish) with archetype shaping
        for i in range(self.points):
            t = (2 * pi * i) / self.points
            ct = cos(t + tilt)
            st = sin(t + tilt)

            # Make "round" ears slightly less tall and more circular
            ow = w * (1.10 if rounder else 1.0)
            oh = h * (0.90 if rounder else 1.0)

            # Mildly pinch the top for "pointed" (only affects near top)
            top_bias = 1.0
            if top_pinched and st > 0.55:
                top_bias = 1.0 - (st - 0.55) * 0.25

            # Ear-like skew: wider near top, narrower near bottom
            top_widen = max(0.0, st) * 0.22
            bottom_narrow = max(0.0, -st) * 0.18
            width_skew = 1.0 + top_widen - bottom_narrow
            x = cx + ct * ow * top_bias * width_skew
            y = cy + st * oh

            # "attached" lobe: extend lower portion down slightly and narrow
            if attached and st < -0.35:
                y -= abs(st + 0.35) * (0.06 * scale)
                x = cx + ct * ow * 0.88

            vertices.append(FaceVertex(name=f"ear_{self.side}_{i}", x=x, y=y, z=cz))

        # Inner “helix” (smaller loop, fewer points)
        inner_points = max(6, self.points // 2)
        iw = w * ear_rng.uniform(0.42, 0.62)
        ih = h * ear_rng.uniform(0.42, 0.62)
        for i in range(inner_points):
            t = (2 * pi * i) / inner_points
            x = cx + cos(t + tilt) * iw + ear_rng.uniform(-0.01, 0.01) * scale
            y = cy + sin(t + tilt) * ih + ear_rng.uniform(-0.01, 0.01) * scale
            vertices.append(FaceVertex(name=f"ear_{self.side}_inner_{i}", x=x, y=y, z=cz))

        # Add a small "concha" stroke for extra variation/readability
        concha_len = h * ear_rng.uniform(0.20, 0.30)
        concha_x = cx + ear_rng.uniform(-0.03, 0.03) * scale
        concha_y0 = cy + ear_rng.uniform(-0.02, 0.02) * scale
        vertices.append(FaceVertex(name=f"ear_{self.side}_concha_0", x=concha_x, y=concha_y0, z=cz))
        vertices.append(FaceVertex(name=f"ear_{self.side}_concha_1", x=concha_x, y=concha_y0 - concha_len, z=cz))

        return vertices

    def generate_edges(self, vertices: List[FaceVertex]) -> List[Tuple[str, str]]:
        edges: List[Tuple[str, str]] = []

        outer = [v for v in vertices if v.name.startswith(f"ear_{self.side}_") and "_inner_" not in v.name]
        inner = [v for v in vertices if v.name.startswith(f"ear_{self.side}_inner_")]

        outer.sort(key=lambda v: int(v.name.split("_")[-1]))
        if inner:
            inner.sort(key=lambda v: int(v.name.split("_")[-1]))

        # Outer loop
        for i in range(len(outer)):
            edges.append((outer[i].name, outer[(i + 1) % len(outer)].name))

        # Inner loop
        if inner:
            for i in range(len(inner)):
                edges.append((inner[i].name, inner[(i + 1) % len(inner)].name))

            # A few connectors (not too many to keep clean)
            connect_count = min(4, len(inner))
            for i in range(connect_count):
                inner_idx = int((i / connect_count) * len(inner))
                outer_idx = int((i / connect_count) * len(outer))
                edges.append((inner[inner_idx].name, outer[outer_idx].name))

        concha = [v for v in vertices if v.name.startswith(f"ear_{self.side}_concha_")]
        concha.sort(key=lambda v: int(v.name.split("_")[-1]))
        if len(concha) == 2:
            edges.append((concha[0].name, concha[1].name))

        return edges

