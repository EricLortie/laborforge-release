"""
Eye Component

Generates left/right eyes around the given anchor(s).
12-point circular/elliptical eyes with mirroring support.
"""

from __future__ import annotations

import random
from math import cos, sin, pi
from typing import List, Tuple

from .base_component import FaceComponent, FaceVertex, AnchorInstance, RNG


class EyeComponent(FaceComponent):
    """Generates left/right eyes around the given anchor(s)."""
    
    def __init__(
        self,
        side: str,              # "left" or "right"
        points: int = 24,       # Doubled for smoother curves
        base_radius: float = 0.12,
        roundness: float = 1.0,  # 1.0 = circle, <1 squashed vertically, >1 squashed horizontally
        inner_points: int = 8,  # Doubled for more detail
        style: str | None = None,  # 'simple' | 'varied' | 'complex' | None
    ) -> None:
        assert side in ("left", "right")
        if style is not None and style not in ("simple", "varied", "complex"):
            style = None
        self.side = side
        self.points = points
        self.base_radius = base_radius
        self.roundness = roundness
        self.inner_points = inner_points
        self.style = style
    
    def get_name(self) -> str:
        return f"eye_{self.side}"
    
    def generate_vertices(
        self,
        anchor: AnchorInstance,
        scale: float,
        rng: RNG,
        style_seed: int | None = None,
    ) -> List[FaceVertex]:
        """Generate eye with style variations - simple, medium, or complex.
        
        If style_seed is provided, uses deterministic style selection for matching left/right eyes.
        """
        cx, cy, cz = anchor.position
        vertices: List[FaceVertex] = []
        
        # Use style_seed for deterministic style if provided, otherwise random
        if style_seed is not None:
            style_rng = random.Random(style_seed)
            complexity = style_rng.random()
        else:
            complexity = rng.random()

        # Allow forcing style from a “character creator” control.
        if self.style == "simple":
            return self._generate_simple_eye(cx, cy, cz, scale, rng, vertices, style_seed)
        if self.style == "varied":
            return self._generate_varied_eye(cx, cy, cz, scale, rng, vertices, style_seed)
        if self.style == "complex":
            return self._generate_complex_eye(cx, cy, cz, scale, rng, vertices, style_seed)

        if complexity < 0.4:
            return self._generate_simple_eye(cx, cy, cz, scale, rng, vertices, style_seed)
        elif complexity < 0.75:
            return self._generate_varied_eye(cx, cy, cz, scale, rng, vertices, style_seed)
        else:
            return self._generate_complex_eye(cx, cy, cz, scale, rng, vertices, style_seed)
    
    def _generate_simple_eye(
        self,
        cx: float, cy: float, cz: float,
        scale: float,
        rng: RNG,
        vertices: List[FaceVertex],
        style_seed: int | None = None,
    ) -> List[FaceVertex]:
        """Generate simple round/elliptical eye."""
        radius = self.base_radius * scale
        inner_radius = radius * 0.4
        radial_jitter = radius * 0.03
        
        # Randomize roundness slightly
        roundness = rng.uniform(0.8, 1.2)
        
        # Outer rim
        for i in range(self.points):
            t = (2 * pi * i) / self.points
            rx = radius * roundness
            ry = radius / roundness
            rjx = rng.uniform(-radial_jitter, radial_jitter)
            rjy = rng.uniform(-radial_jitter, radial_jitter)
            
            x = cx + cos(t) * rx + rjx
            y = cy + sin(t) * ry + rjy
            
            vertices.append(FaceVertex(name=f"eye_{self.side}_{i}", x=x, y=y, z=cz))
        
        # Inner iris/pupil (fixed 8 points for simple - doubled)
        inner_points = 8
        for i in range(inner_points):
            t = (2 * pi * i) / inner_points
            rx = inner_radius * roundness
            ry = inner_radius / roundness
            x = cx + cos(t) * rx
            y = cy + sin(t) * ry
            vertices.append(FaceVertex(name=f"eye_{self.side}_inner_{i}", x=x, y=y, z=cz))
        
        return vertices
    
    def _generate_varied_eye(
        self,
        cx: float, cy: float, cz: float,
        scale: float,
        rng: RNG,
        vertices: List[FaceVertex],
        style_seed: int | None = None,
    ) -> List[FaceVertex]:
        """Generate eye with varied shapes: almond, wide, narrow, etc."""
        radius = self.base_radius * scale
        inner_radius = radius * 0.4
        radial_jitter = radius * 0.04
        
        # Choose eye shape style (deterministic if style_seed provided)
        if style_seed is not None:
            style_rng = random.Random(style_seed + 1)  # Offset for shape selection
            shape_style = style_rng.choice(['almond', 'wide', 'narrow', 'upturned', 'downturned'])
        else:
            shape_style = rng.choice(['almond', 'wide', 'narrow', 'upturned', 'downturned'])
        
        # Variable inner points (6-12 - doubled)
        inner_points = rng.randint(6, 12)
        
        if shape_style == 'almond':
            # Almond-shaped: wider horizontally, pointed at ends
            roundness = rng.uniform(1.3, 1.6)  # Wider
            point_factor = rng.uniform(0.7, 0.9)  # Pointed ends
        elif shape_style == 'wide':
            # Wide: very wide horizontally
            roundness = rng.uniform(1.5, 2.0)
            point_factor = 1.0
        elif shape_style == 'narrow':
            # Narrow: tall and thin
            roundness = rng.uniform(0.5, 0.7)
            point_factor = 1.0
        elif shape_style == 'upturned':
            # Upturned: slightly angled up at outer corner
            roundness = rng.uniform(1.0, 1.3)
            point_factor = 0.8
        else:  # downturned
            # Downturned: slightly angled down at outer corner
            roundness = rng.uniform(1.0, 1.3)
            point_factor = 0.8
        
        # Outer rim with shape variation
        for i in range(self.points):
            t = (2 * pi * i) / self.points
            
            # Apply shape-specific modifications
            if shape_style in ['almond', 'upturned', 'downturned']:
                # Pointed ends for almond/upturned/downturned
                angle_factor = 1.0 - abs(cos(t)) * (1.0 - point_factor)
            else:
                angle_factor = 1.0
            
            rx = radius * roundness * angle_factor
            ry = radius / roundness
            
            # Angle adjustment for upturned/downturned
            if shape_style == 'upturned':
                # Rotate slightly up at outer corners
                angle_offset = sin(t) * 0.1 if self.side == 'right' else -sin(t) * 0.1
                t_adjusted = t + angle_offset
            elif shape_style == 'downturned':
                # Rotate slightly down at outer corners
                angle_offset = -sin(t) * 0.1 if self.side == 'right' else sin(t) * 0.1
                t_adjusted = t + angle_offset
            else:
                t_adjusted = t
            
            rjx = rng.uniform(-radial_jitter, radial_jitter)
            rjy = rng.uniform(-radial_jitter, radial_jitter)
            
            x = cx + cos(t_adjusted) * rx + rjx
            y = cy + sin(t_adjusted) * ry + rjy
            
            vertices.append(FaceVertex(name=f"eye_{self.side}_{i}", x=x, y=y, z=cz))
        
        # Inner iris/pupil with variable points
        for i in range(inner_points):
            t = (2 * pi * i) / inner_points
            rx = inner_radius * roundness
            ry = inner_radius / roundness
            x = cx + cos(t) * rx
            y = cy + sin(t) * ry
            vertices.append(FaceVertex(name=f"eye_{self.side}_inner_{i}", x=x, y=y, z=cz))
        
        return vertices
    
    def _generate_complex_eye(
        self,
        cx: float, cy: float, cz: float,
        scale: float,
        rng: RNG,
        vertices: List[FaceVertex],
        style_seed: int | None = None,
    ) -> List[FaceVertex]:
        """Generate complex eye with multiple layers and detailed structure."""
        radius = self.base_radius * scale
        inner_radius = radius * 0.4
        mid_radius = radius * 0.65  # Middle layer for iris detail
        radial_jitter = radius * 0.05
        
        # Choose complex shape style (deterministic if style_seed provided)
        if style_seed is not None:
            style_rng = random.Random(style_seed + 2)  # Offset for complex shape selection
            shape_style = style_rng.choice(['almond', 'wide', 'narrow', 'dramatic', 'cat-like'])
        else:
            shape_style = rng.choice(['almond', 'wide', 'narrow', 'dramatic', 'cat-like'])
        
        # Variable inner points (8-16 - doubled)
        inner_points = rng.randint(8, 16)
        mid_points = rng.randint(12, 20)  # Middle layer points (doubled)
        
        # Determine roundness based on style
        if shape_style == 'almond':
            roundness = rng.uniform(1.4, 1.8)
            point_factor = rng.uniform(0.6, 0.8)
        elif shape_style == 'wide':
            roundness = rng.uniform(1.6, 2.2)
            point_factor = 1.0
        elif shape_style == 'narrow':
            roundness = rng.uniform(0.4, 0.6)
            point_factor = 1.0
        elif shape_style == 'dramatic':
            roundness = rng.uniform(1.2, 1.6)
            point_factor = rng.uniform(0.5, 0.7)  # Very pointed
        else:  # cat-like
            roundness = rng.uniform(1.5, 2.0)
            point_factor = rng.uniform(0.4, 0.6)  # Very pointed, wide
        
        # Outer rim with complex shape
        for i in range(self.points):
            t = (2 * pi * i) / self.points
            
            # Apply shape-specific modifications
            if shape_style in ['almond', 'dramatic', 'cat-like']:
                angle_factor = 1.0 - abs(cos(t)) * (1.0 - point_factor)
            else:
                angle_factor = 1.0
            
            rx = radius * roundness * angle_factor
            ry = radius / roundness
            
            # Additional variation for dramatic/cat-like
            if shape_style in ['dramatic', 'cat-like']:
                # Add more angular variation
                variation = sin(t * 2) * 0.1
                rx *= (1.0 + variation)
            
            rjx = rng.uniform(-radial_jitter, radial_jitter)
            rjy = rng.uniform(-radial_jitter, radial_jitter)
            
            x = cx + cos(t) * rx + rjx
            y = cy + sin(t) * ry + rjy
            
            vertices.append(FaceVertex(name=f"eye_{self.side}_{i}", x=x, y=y, z=cz))
        
        # Middle layer (iris detail)
        for i in range(mid_points):
            t = (2 * pi * i) / mid_points
            rx = mid_radius * roundness
            ry = mid_radius / roundness
            # Slight variation
            variation = rng.uniform(0.95, 1.05)
            x = cx + cos(t) * rx * variation
            y = cy + sin(t) * ry * variation
            vertices.append(FaceVertex(name=f"eye_{self.side}_mid_{i}", x=x, y=y, z=cz))
        
        # Inner iris/pupil with variable points
        for i in range(inner_points):
            t = (2 * pi * i) / inner_points
            rx = inner_radius * roundness
            ry = inner_radius / roundness
            x = cx + cos(t) * rx
            y = cy + sin(t) * ry
            vertices.append(FaceVertex(name=f"eye_{self.side}_inner_{i}", x=x, y=y, z=cz))
        
        return vertices
    
    def generate_edges(
        self,
        vertices: List[FaceVertex],
    ) -> List[Tuple[str, str]]:
        """Connect outer rim, middle layer (if present), inner points, with variable radial connections."""
        edges: List[Tuple[str, str]] = []
        
        # Separate vertices by type
        outer = [v for v in vertices if '_inner_' not in v.name and '_mid_' not in v.name]
        mid = [v for v in vertices if '_mid_' in v.name]
        inner = [v for v in vertices if '_inner_' in v.name]
        
        # Sort by index
        outer.sort(key=lambda v: int(v.name.split("_")[-1]))
        if mid:
            mid.sort(key=lambda v: int(v.name.split("_")[-1]))
        if inner:
            inner.sort(key=lambda v: int(v.name.split("_")[-1]))
        
        # Connect outer rim in a loop
        for i in range(len(outer)):
            a = outer[i].name
            b = outer[(i + 1) % len(outer)].name
            edges.append((a, b))
        
        # Connect middle layer in a loop (if present)
        if mid:
            for i in range(len(mid)):
                a = mid[i].name
                b = mid[(i + 1) % len(mid)].name
                edges.append((a, b))
            
            # Connect middle to outer (variable radial connections)
            # Use fewer connections for cleaner look
            connection_count = min(len(mid), len(outer) // 2)
            for i in range(connection_count):
                mid_idx = int((i / connection_count) * len(mid))
                outer_idx = int((i / connection_count) * len(outer))
                edges.append((mid[mid_idx].name, outer[outer_idx].name))
        
        # Connect inner points in a loop
        if inner:
            for i in range(len(inner)):
                a = inner[i].name
                b = inner[(i + 1) % len(inner)].name
                edges.append((a, b))
            
            # Connect inner to outer/mid with VARIABLE radial connections
            # Number of connections varies based on inner point count
            # More inner points = more connections, but not always all
            if mid:
                # Connect inner to middle layer (preferred)
                connection_count = min(len(inner), len(mid))
                for i in range(connection_count):
                    inner_idx = int((i / connection_count) * len(inner))
                    mid_idx = int((i / connection_count) * len(mid))
                    edges.append((inner[inner_idx].name, mid[mid_idx].name))
            else:
                # Connect inner directly to outer (variable count)
                # Use 2-4 connections depending on inner point count
                connection_count = min(len(inner), max(2, len(inner) // 2))
                for i in range(connection_count):
                    inner_idx = int((i / connection_count) * len(inner))
                    outer_idx = int((i / connection_count) * len(outer))
                    edges.append((inner[inner_idx].name, outer[outer_idx].name))
        
        return edges

