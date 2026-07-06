"""
Mouth Component

Generates a simple open mouth: upper arc + lower arc.
"""

from __future__ import annotations

from typing import List, Tuple

from .base_component import FaceComponent, FaceVertex, AnchorInstance, RNG


class MouthComponent(FaceComponent):
    """Generates a simple open mouth: upper arc + lower arc."""
    
    def __init__(
        self,
        segments: int = 16,  # Doubled for smoother lip curves
        base_width: float = 0.4,
        base_height: float = 0.15,
        inner_points: int = 16,  # Doubled for better horizontal opening visualization
        style: str | None = None,  # 'simple' | 'varied' | 'complex' | None
    ) -> None:
        if style is not None and style not in ("simple", "varied", "complex"):
            style = None
        self.segments = segments
        self.base_width = base_width
        self.base_height = base_height
        self.inner_points = inner_points
        self.style = style
    
    def get_name(self) -> str:
        return "mouth"
    
    def generate_vertices(
        self,
        anchor: AnchorInstance,
        scale: float,
        rng: RNG,
        style_seed: int | None = None,
    ) -> List[FaceVertex]:
        """Generate mouth with style variations."""
        cx, cy, cz = anchor.position
        vertices: List[FaceVertex] = []
        
        # Randomly choose complexity: 0.0 = simple, 1.0 = very complex
        complexity = rng.random()

        if self.style == "simple":
            return self._generate_simple_mouth(cx, cy, cz, scale, rng, vertices)
        if self.style == "varied":
            return self._generate_varied_mouth(cx, cy, cz, scale, rng, vertices)
        if self.style == "complex":
            return self._generate_complex_mouth(cx, cy, cz, scale, rng, vertices)

        if complexity < 0.4:
            return self._generate_simple_mouth(cx, cy, cz, scale, rng, vertices)
        elif complexity < 0.75:
            return self._generate_varied_mouth(cx, cy, cz, scale, rng, vertices)
        else:
            return self._generate_complex_mouth(cx, cy, cz, scale, rng, vertices)
    
    def _generate_simple_mouth(
        self,
        cx: float, cy: float, cz: float,
        scale: float,
        rng: RNG,
        vertices: List[FaceVertex]
    ) -> List[FaceVertex]:
        """Generate simple mouth."""
        width = self.base_width * scale
        height = self.base_height * scale
        inner_width = width * 0.6
        inner_points = 12  # Fixed for simple (doubled)
        
        # Upper lip
        for i in range(self.segments + 1):
            t = i / self.segments
            x = cx + (t - 0.5) * width
            y = cy + height * (1 - (2 * (t - 0.5)) ** 2)
            vertices.append(FaceVertex(name=f"mouth_upper_{i}", x=x, y=y, z=cz))
        
        # Lower lip
        for i in range(self.segments + 1):
            t = i / self.segments
            x = cx + (0.5 - t) * width
            y = cy - height * (1 - (2 * (t - 0.5)) ** 2)
            vertices.append(FaceVertex(name=f"mouth_lower_{i}", x=x, y=y, z=cz))
        
        # Inner mouth
        for i in range(inner_points):
            t = i / (inner_points - 1) if inner_points > 1 else 0.0
            x = cx + (t - 0.5) * inner_width
            y = cy
            vertices.append(FaceVertex(name=f"mouth_inner_{i}", x=x, y=y, z=cz))
        
        return vertices
    
    def _generate_varied_mouth(
        self,
        cx: float, cy: float, cz: float,
        scale: float,
        rng: RNG,
        vertices: List[FaceVertex]
    ) -> List[FaceVertex]:
        """Generate mouth with varied widths and shapes."""
        # Choose style
        style = rng.choice(['wide', 'narrow', 'full', 'thin'])
        
        if style == 'wide':
            width = self.base_width * scale * rng.uniform(1.2, 1.5)
            height = self.base_height * scale * rng.uniform(0.8, 1.0)
        elif style == 'narrow':
            width = self.base_width * scale * rng.uniform(0.7, 0.9)
            height = self.base_height * scale * rng.uniform(1.0, 1.2)
        elif style == 'full':
            width = self.base_width * scale * rng.uniform(1.0, 1.3)
            height = self.base_height * scale * rng.uniform(1.1, 1.4)
        else:  # thin
            width = self.base_width * scale * rng.uniform(0.9, 1.1)
            height = self.base_height * scale * rng.uniform(0.6, 0.9)
        
        inner_width = width * rng.uniform(0.5, 0.7)
        inner_points = rng.randint(12, 20)  # Doubled
        
        # Upper lip with variation
        for i in range(self.segments + 1):
            t = i / self.segments
            x = cx + (t - 0.5) * width
            # Add slight variation to curve
            curve_variation = rng.uniform(0.9, 1.1)
            y = cy + height * (1 - (2 * (t - 0.5)) ** 2) * curve_variation
            vertices.append(FaceVertex(name=f"mouth_upper_{i}", x=x, y=y, z=cz))
        
        # Lower lip
        for i in range(self.segments + 1):
            t = i / self.segments
            x = cx + (0.5 - t) * width
            curve_variation = rng.uniform(0.9, 1.1)
            y = cy - height * (1 - (2 * (t - 0.5)) ** 2) * curve_variation
            vertices.append(FaceVertex(name=f"mouth_lower_{i}", x=x, y=y, z=cz))
        
        # Inner mouth
        for i in range(inner_points):
            t = i / (inner_points - 1) if inner_points > 1 else 0.0
            x = cx + (t - 0.5) * inner_width
            y = cy
            vertices.append(FaceVertex(name=f"mouth_inner_{i}", x=x, y=y, z=cz))
        
        return vertices
    
    def _generate_complex_mouth(
        self,
        cx: float, cy: float, cz: float,
        scale: float,
        rng: RNG,
        vertices: List[FaceVertex]
    ) -> List[FaceVertex]:
        """Generate complex mouth with more detail."""
        # More variation
        width = self.base_width * scale * rng.uniform(0.8, 1.4)
        height = self.base_height * scale * rng.uniform(0.7, 1.3)
        inner_width = width * rng.uniform(0.5, 0.7)
        inner_points = rng.randint(16, 24)  # Doubled
        
        # Use more segments for complex
        segments = self.segments + rng.randint(0, 4)
        
        # Upper lip with more variation
        for i in range(segments + 1):
            t = i / segments
            x = cx + (t - 0.5) * width
            # More complex curve
            base_curve = (1 - (2 * (t - 0.5)) ** 2)
            variation = rng.uniform(0.85, 1.15)
            y = cy + height * base_curve * variation
            vertices.append(FaceVertex(name=f"mouth_upper_{i}", x=x, y=y, z=cz))
        
        # Lower lip
        for i in range(segments + 1):
            t = i / segments
            x = cx + (0.5 - t) * width
            base_curve = (1 - (2 * (t - 0.5)) ** 2)
            variation = rng.uniform(0.85, 1.15)
            y = cy - height * base_curve * variation
            vertices.append(FaceVertex(name=f"mouth_lower_{i}", x=x, y=y, z=cz))
        
        # Inner mouth with more points
        for i in range(inner_points):
            t = i / (inner_points - 1) if inner_points > 1 else 0.0
            x = cx + (t - 0.5) * inner_width
            y = cy
            vertices.append(FaceVertex(name=f"mouth_inner_{i}", x=x, y=y, z=cz))
        
        return vertices
    
    def generate_edges(
        self,
        vertices: List[FaceVertex],
    ) -> List[Tuple[str, str]]:
        edges: List[Tuple[str, str]] = []
        
        upper = [v for v in vertices if v.name.startswith("mouth_upper_")]
        lower = [v for v in vertices if v.name.startswith("mouth_lower_")]
        inner = [v for v in vertices if v.name.startswith("mouth_inner_")]
        
        # sort by index
        upper.sort(key=lambda v: int(v.name.split("_")[-1]))
        lower.sort(key=lambda v: int(v.name.split("_")[-1]))
        inner.sort(key=lambda v: int(v.name.split("_")[-1]))
        
        # connect upper lip
        for a, b in zip(upper, upper[1:]):
            edges.append((a.name, b.name))
        
        # connect lower lip
        for a, b in zip(lower, lower[1:]):
            edges.append((a.name, b.name))
        
        # connect inner mouth opening (just the horizontal line, no radial connections)
        if inner:
            for a, b in zip(inner, inner[1:]):
                edges.append((a.name, b.name))
        
        # connect corners (upper_0 ↔ lower_last, upper_last ↔ lower_0)
        if upper and lower:
            edges.append((upper[0].name, lower[-1].name))
            edges.append((upper[-1].name, lower[0].name))
        
        return edges

