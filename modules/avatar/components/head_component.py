"""
Head Component

Generates head outline with multiple shape options:
- ellipse: Traditional oval human head
- diamond: Angular diamond shape
- hexagon: Six-sided geometric shape
- octagon: Eight-sided mechanical shape
- organic: Flowing asymmetric organic shape
- angular: Sharp angular geometric shape
"""

from __future__ import annotations

from math import cos, sin, pi, sqrt
from typing import List, Tuple

from .base_component import FaceComponent, FaceVertex, AnchorInstance, RNG


class HeadComponent(FaceComponent):
    """Generates head outline with multiple shape options."""

    def __init__(
        self,
        base_width: float = 0.9,
        base_height: float = 1.2,
        segments: int = 32,
        shape: str = "ellipse",  # ellipse, diamond, hexagon, octagon, organic, angular
        vertex_jitter: float = 0.0,  # Random displacement amount
        inner_detail: bool = False,  # Add inner structural lines
    ) -> None:
        self.base_width = base_width
        self.base_height = base_height
        self.segments = segments
        self.shape = shape
        self.vertex_jitter = vertex_jitter
        self.inner_detail = inner_detail

    def get_name(self) -> str:
        return "head"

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

        if self.shape == "diamond":
            return self._generate_diamond(cx, cy, cz, width, height, rng)
        elif self.shape == "hexagon":
            return self._generate_hexagon(cx, cy, cz, width, height, rng)
        elif self.shape == "octagon":
            return self._generate_octagon(cx, cy, cz, width, height, rng)
        elif self.shape == "organic":
            return self._generate_organic(cx, cy, cz, width, height, rng)
        elif self.shape == "angular":
            return self._generate_angular(cx, cy, cz, width, height, rng)
        else:
            return self._generate_ellipse(cx, cy, cz, width, height, rng)

    def _apply_jitter(self, x: float, y: float, rng: RNG) -> Tuple[float, float]:
        """Apply random jitter to coordinates."""
        if self.vertex_jitter > 0:
            x += rng.uniform(-self.vertex_jitter, self.vertex_jitter)
            y += rng.uniform(-self.vertex_jitter, self.vertex_jitter)
        return x, y

    def _generate_ellipse(
        self, cx: float, cy: float, cz: float,
        width: float, height: float, rng: RNG
    ) -> List[FaceVertex]:
        """Standard elliptical head shape."""
        vertices: List[FaceVertex] = []

        for i in range(self.segments):
            t = i / self.segments
            angle = 2 * pi * t
            x = cx + (width / 2) * cos(angle)
            y = cy + (height / 2) * sin(angle)
            x, y = self._apply_jitter(x, y, rng)
            vertices.append(FaceVertex(name=f"head_{i}", x=x, y=y, z=cz))

        if self.inner_detail:
            vertices.extend(self._generate_inner_ellipse(cx, cy, cz, width * 0.7, height * 0.7, rng))

        return vertices

    def _generate_inner_ellipse(
        self, cx: float, cy: float, cz: float,
        width: float, height: float, rng: RNG
    ) -> List[FaceVertex]:
        """Inner ellipse for detail."""
        vertices: List[FaceVertex] = []
        inner_segments = self.segments // 2

        for i in range(inner_segments):
            t = i / inner_segments
            angle = 2 * pi * t
            x = cx + (width / 2) * cos(angle)
            y = cy + (height / 2) * sin(angle)
            vertices.append(FaceVertex(name=f"head_inner_{i}", x=x, y=y, z=cz))

        return vertices

    def _generate_diamond(
        self, cx: float, cy: float, cz: float,
        width: float, height: float, rng: RNG
    ) -> List[FaceVertex]:
        """Diamond/rhombus head shape with faceted edges."""
        vertices: List[FaceVertex] = []

        # Main diamond points
        points = [
            (cx, cy + height / 2),           # Top
            (cx + width / 2, cy),            # Right
            (cx, cy - height / 2),           # Bottom
            (cx - width / 2, cy),            # Left
        ]

        # Add intermediate points for each edge
        idx = 0
        for i in range(4):
            p1 = points[i]
            p2 = points[(i + 1) % 4]

            # Add subdivisions along each edge
            subdivisions = self.segments // 4
            for j in range(subdivisions):
                t = j / subdivisions
                x = p1[0] + (p2[0] - p1[0]) * t
                y = p1[1] + (p2[1] - p1[1]) * t
                x, y = self._apply_jitter(x, y, rng)
                vertices.append(FaceVertex(name=f"head_{idx}", x=x, y=y, z=cz))
                idx += 1

        # Add inner facet lines for crystalline look
        if self.inner_detail:
            # Center point
            vertices.append(FaceVertex(name="head_center", x=cx, y=cy, z=cz))
            # Mid-points on edges
            for i, (px, py) in enumerate(points):
                mx = cx + (px - cx) * 0.5
                my = cy + (py - cy) * 0.5
                vertices.append(FaceVertex(name=f"head_facet_{i}", x=mx, y=my, z=cz))

        return vertices

    def _generate_hexagon(
        self, cx: float, cy: float, cz: float,
        width: float, height: float, rng: RNG
    ) -> List[FaceVertex]:
        """Hexagonal head shape."""
        vertices: List[FaceVertex] = []

        # 6 vertices for hexagon, stretched to fit width/height
        idx = 0
        for i in range(6):
            angle = (2 * pi * i / 6) - pi / 2  # Start from top
            x = cx + (width / 2) * cos(angle)
            y = cy + (height / 2) * sin(angle)

            # Add main vertex
            x, y = self._apply_jitter(x, y, rng)
            vertices.append(FaceVertex(name=f"head_{idx}", x=x, y=y, z=cz))
            idx += 1

            # Add intermediate vertices along edge
            if self.segments > 6:
                next_angle = (2 * pi * ((i + 1) % 6) / 6) - pi / 2
                next_x = cx + (width / 2) * cos(next_angle)
                next_y = cy + (height / 2) * sin(next_angle)

                subdivisions = (self.segments - 6) // 6
                for j in range(1, subdivisions + 1):
                    t = j / (subdivisions + 1)
                    ix = x + (next_x - x) * t
                    iy = y + (next_y - y) * t
                    ix, iy = self._apply_jitter(ix, iy, rng)
                    vertices.append(FaceVertex(name=f"head_{idx}", x=ix, y=iy, z=cz))
                    idx += 1

        # Inner hexagon for detail
        if self.inner_detail:
            for i in range(6):
                angle = (2 * pi * i / 6) - pi / 2
                x = cx + (width / 2) * 0.6 * cos(angle)
                y = cy + (height / 2) * 0.6 * sin(angle)
                vertices.append(FaceVertex(name=f"head_inner_{i}", x=x, y=y, z=cz))

        return vertices

    def _generate_octagon(
        self, cx: float, cy: float, cz: float,
        width: float, height: float, rng: RNG
    ) -> List[FaceVertex]:
        """Octagonal head shape - mechanical/robotic look."""
        vertices: List[FaceVertex] = []

        idx = 0
        for i in range(8):
            angle = (2 * pi * i / 8) - pi / 2  # Start from top
            x = cx + (width / 2) * cos(angle)
            y = cy + (height / 2) * sin(angle)

            x, y = self._apply_jitter(x, y, rng)
            vertices.append(FaceVertex(name=f"head_{idx}", x=x, y=y, z=cz))
            idx += 1

            # Add intermediate vertices
            if self.segments > 8:
                next_angle = (2 * pi * ((i + 1) % 8) / 8) - pi / 2
                next_x = cx + (width / 2) * cos(next_angle)
                next_y = cy + (height / 2) * sin(next_angle)

                subdivisions = (self.segments - 8) // 8
                for j in range(1, subdivisions + 1):
                    t = j / (subdivisions + 1)
                    ix = x + (next_x - x) * t
                    iy = y + (next_y - y) * t
                    ix, iy = self._apply_jitter(ix, iy, rng)
                    vertices.append(FaceVertex(name=f"head_{idx}", x=ix, y=iy, z=cz))
                    idx += 1

        # Add panel seam lines for robotic look
        if self.inner_detail:
            # Vertical center seam
            for i in range(5):
                y = cy - height/2 + (height * i / 4)
                vertices.append(FaceVertex(name=f"head_seam_v_{i}", x=cx, y=y, z=cz))

            # Horizontal seams
            for i in range(3):
                y = cy - height/4 + (height/2 * i / 2)
                for side in [-1, 1]:
                    x = cx + side * width * 0.3
                    vertices.append(FaceVertex(
                        name=f"head_seam_h_{i}_{'+' if side > 0 else '-'}",
                        x=x, y=y, z=cz
                    ))

        return vertices

    def _generate_organic(
        self, cx: float, cy: float, cz: float,
        width: float, height: float, rng: RNG
    ) -> List[FaceVertex]:
        """Organic flowing head shape with asymmetric curves."""
        vertices: List[FaceVertex] = []

        for i in range(self.segments):
            t = i / self.segments
            angle = 2 * pi * t

            # Base ellipse with organic variation
            noise1 = rng.uniform(0.9, 1.1)
            noise2 = rng.uniform(0.95, 1.05)

            # Add flowing wave pattern
            wave = sin(angle * 3) * 0.08 + sin(angle * 5) * 0.04

            rx = (width / 2) * noise1 * (1 + wave)
            ry = (height / 2) * noise2

            x = cx + rx * cos(angle)
            y = cy + ry * sin(angle)

            # Extra jitter for organic feel
            x += rng.uniform(-0.02, 0.02)
            y += rng.uniform(-0.02, 0.02)

            vertices.append(FaceVertex(name=f"head_{i}", x=x, y=y, z=cz))

        # Add flowing inner curves
        if self.inner_detail:
            inner_segments = self.segments // 3
            for i in range(inner_segments):
                t = i / inner_segments
                angle = 2 * pi * t + rng.uniform(-0.1, 0.1)

                r = 0.5 + rng.uniform(-0.1, 0.1)
                x = cx + (width / 2) * r * cos(angle)
                y = cy + (height / 2) * r * sin(angle)

                vertices.append(FaceVertex(name=f"head_flow_{i}", x=x, y=y, z=cz))

        return vertices

    def _generate_angular(
        self, cx: float, cy: float, cz: float,
        width: float, height: float, rng: RNG
    ) -> List[FaceVertex]:
        """Sharp angular geometric head with faceted appearance."""
        vertices: List[FaceVertex] = []

        # Create irregular polygon with sharp angles
        num_points = rng.randint(7, 12)
        angles = sorted([rng.uniform(0, 2 * pi) for _ in range(num_points)])

        idx = 0
        for i, angle in enumerate(angles):
            # Vary radius for each point
            r_variation = rng.uniform(0.8, 1.0)
            x = cx + (width / 2) * r_variation * cos(angle)
            y = cy + (height / 2) * r_variation * sin(angle)

            vertices.append(FaceVertex(name=f"head_{idx}", x=x, y=y, z=cz))
            idx += 1

            # Add edge subdivisions
            if self.segments > num_points:
                next_angle = angles[(i + 1) % num_points]
                if next_angle < angle:
                    next_angle += 2 * pi

                next_r = rng.uniform(0.8, 1.0)
                next_x = cx + (width / 2) * next_r * cos(next_angle)
                next_y = cy + (height / 2) * next_r * sin(next_angle)

                subdivisions = max(1, (self.segments - num_points) // num_points)
                for j in range(1, subdivisions + 1):
                    t = j / (subdivisions + 1)
                    ix = x + (next_x - x) * t
                    iy = y + (next_y - y) * t
                    vertices.append(FaceVertex(name=f"head_{idx}", x=ix, y=iy, z=cz))
                    idx += 1

        # Inner angular structure
        if self.inner_detail:
            inner_points = num_points // 2
            for i in range(inner_points):
                angle = (2 * pi * i / inner_points) + rng.uniform(-0.2, 0.2)
                r = rng.uniform(0.3, 0.5)
                x = cx + (width / 2) * r * cos(angle)
                y = cy + (height / 2) * r * sin(angle)
                vertices.append(FaceVertex(name=f"head_inner_{i}", x=x, y=y, z=cz))

        return vertices

    def generate_edges(
        self,
        vertices: List[FaceVertex],
    ) -> List[Tuple[str, str]]:
        """Generate edges connecting vertices."""
        edges: List[Tuple[str, str]] = []

        # Separate outer and inner vertices
        outer = [v for v in vertices if not any(x in v.name for x in ['_inner_', '_facet_', '_seam_', '_flow_', '_center'])]
        inner = [v for v in vertices if '_inner_' in v.name]
        facets = [v for v in vertices if '_facet_' in v.name]
        seams_v = [v for v in vertices if '_seam_v_' in v.name]
        seams_h = [v for v in vertices if '_seam_h_' in v.name]
        flow = [v for v in vertices if '_flow_' in v.name]
        center = [v for v in vertices if '_center' in v.name]

        # Helper to extract index from vertex name
        def get_idx(v: FaceVertex) -> int:
            parts = v.name.split("_")
            try:
                return int(parts[-1])
            except ValueError:
                return 0

        # Connect outer vertices in a loop
        outer_sorted = sorted(outer, key=get_idx)
        for i in range(len(outer_sorted)):
            a = outer_sorted[i].name
            b = outer_sorted[(i + 1) % len(outer_sorted)].name
            edges.append((a, b))

        # Connect inner vertices if present
        if inner:
            inner_sorted = sorted(inner, key=get_idx)
            for i in range(len(inner_sorted)):
                a = inner_sorted[i].name
                b = inner_sorted[(i + 1) % len(inner_sorted)].name
                edges.append((a, b))

            # Connect inner to outer at intervals
            if outer_sorted:
                step = max(1, len(outer_sorted) // len(inner_sorted))
                for i, iv in enumerate(inner_sorted):
                    outer_idx = (i * step) % len(outer_sorted)
                    edges.append((iv.name, outer_sorted[outer_idx].name))

        # Connect facets to center and corners (for diamond shape)
        if facets and center:
            center_v = center[0]
            for fv in facets:
                edges.append((center_v.name, fv.name))
            # Connect facets to each other
            facets_sorted = sorted(facets, key=get_idx)
            for i in range(len(facets_sorted)):
                a = facets_sorted[i].name
                b = facets_sorted[(i + 1) % len(facets_sorted)].name
                edges.append((a, b))

        # Connect seam lines (for robotic)
        if seams_v:
            seams_v_sorted = sorted(seams_v, key=get_idx)
            for i in range(len(seams_v_sorted) - 1):
                edges.append((seams_v_sorted[i].name, seams_v_sorted[i + 1].name))

        # Connect flow lines (for organic)
        if flow:
            flow_sorted = sorted(flow, key=get_idx)
            for i in range(len(flow_sorted)):
                a = flow_sorted[i].name
                b = flow_sorted[(i + 1) % len(flow_sorted)].name
                edges.append((a, b))

        return edges

