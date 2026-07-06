"""
Hair Component

Generates hair outline with varying complexity - from simple line to complex multi-layer hair with curls and waves.
"""

from __future__ import annotations

from math import cos, sin, pi
from typing import List, Tuple

from .base_component import FaceComponent, FaceVertex, AnchorInstance, RNG


class HairComponent(FaceComponent):
    """Generates hair outline with randomized complexity."""
    
    def __init__(
        self,
        base_width: float = 1.0,  # Wider than head to extend beyond
        base_height: float = 0.3,  # Height of hair volume
        segments: int = 48,  # Doubled for smoother complex hair shapes
        style: str | None = None,  # 'simple' | 'wavy' | 'complex' | None
    ) -> None:
        if style is not None and style not in ("simple", "wavy", "complex"):
            style = None
        self.base_width = base_width
        self.base_height = base_height
        self.segments = segments
        self.style = style
    
    def get_name(self) -> str:
        return "hair"
    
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
        
        # Randomly choose complexity: 0.0 = simple line, 1.0 = very complex
        complexity = rng.random()

        if self.style == "simple":
            return self._generate_simple_hair(cx, cy, cz, width, height, vertices)
        if self.style == "wavy":
            return self._generate_wavy_hair(cx, cy, cz, width, height, vertices, rng)
        if self.style == "complex":
            return self._generate_complex_hair(cx, cy, cz, width, height, vertices, rng)

        if complexity < 0.3:
            return self._generate_simple_hair(cx, cy, cz, width, height, vertices)
        elif complexity < 0.7:
            return self._generate_wavy_hair(cx, cy, cz, width, height, vertices, rng)
        else:
            return self._generate_complex_hair(cx, cy, cz, width, height, vertices, rng)
    
    def _generate_simple_hair(
        self,
        cx: float, cy: float, cz: float,
        width: float, height: float,
        vertices: List[FaceVertex]
    ) -> List[FaceVertex]:
        """Generate simple curved hairline (original behavior)."""
        for i in range(self.segments + 1):
            t = i / self.segments
            x = cx + (t - 0.5) * width
            normalized_x = (t - 0.5) * 2
            curve_factor = cos(normalized_x * pi / 2)
            y = cy + height * curve_factor
            vertices.append(FaceVertex(name=f"hair_{i}", x=x, y=y, z=cz))
            # Add a second contour just below to give the hairline more weight ("oomph")
            vertices.append(FaceVertex(name=f"hair_outline_{i}", x=x, y=y - height * 0.08, z=cz))
        return vertices
    
    def _generate_wavy_hair(
        self,
        cx: float, cy: float, cz: float,
        width: float, height: float,
        vertices: List[FaceVertex],
        rng: RNG
    ) -> List[FaceVertex]:
        """Generate wavy hair with volume and waves."""
        wave_count = rng.uniform(2, 4)  # 2-4 waves across the hairline
        wave_amplitude = height * rng.uniform(0.3, 0.6)
        volume_factor = rng.uniform(0.2, 0.4)  # How much hair extends upward
        
        vertex_idx = 0
        for i in range(self.segments + 1):
            t = i / self.segments
            x = cx + (t - 0.5) * width
            
            # Base curve (hairline shape)
            normalized_x = (t - 0.5) * 2
            base_curve = cos(normalized_x * pi / 2)
            
            # Add waves
            wave = sin(t * wave_count * pi * 2) * wave_amplitude
            
            # Add volume (hair extends upward more in center)
            volume = base_curve * volume_factor * height
            
            y = cy + height * base_curve + wave + volume
            
            vertices.append(FaceVertex(name=f"hair_{vertex_idx}", x=x, y=y, z=cz))
            vertices.append(FaceVertex(name=f"hair_outline_{vertex_idx}", x=x, y=y - height * 0.08, z=cz))
            vertex_idx += 1
        
        # Add a second layer for depth (slightly behind and varied)
        layer_offset = height * 0.15
        for i in range(0, self.segments + 1, 2):  # Every other point for second layer
            t = i / self.segments
            x = cx + (t - 0.5) * width + rng.uniform(-0.02, 0.02)  # Slight horizontal variation
            normalized_x = (t - 0.5) * 2
            base_curve = cos(normalized_x * pi / 2)
            wave = sin(t * wave_count * pi * 2) * wave_amplitude * 0.8
            volume = base_curve * volume_factor * height
            y = cy + height * base_curve + wave + volume - layer_offset
            vertices.append(FaceVertex(name=f"hair_layer2_{vertex_idx}", x=x, y=y, z=cz))
            vertex_idx += 1
        
        return vertices
    
    def _generate_complex_hair(
        self,
        cx: float, cy: float, cz: float,
        width: float, height: float,
        vertices: List[FaceVertex],
        rng: RNG
    ) -> List[FaceVertex]:
        """Generate complex multi-layer hair with curls, swirls, and volume."""
        # Main hairline with waves
        wave_count = rng.uniform(3, 5)
        wave_amplitude = height * rng.uniform(0.4, 0.7)
        volume_factor = rng.uniform(0.3, 0.5)
        
        vertex_idx = 0
        
        # Primary hairline layer
        for i in range(self.segments + 1):
            t = i / self.segments
            x = cx + (t - 0.5) * width
            normalized_x = (t - 0.5) * 2
            base_curve = cos(normalized_x * pi / 2)
            
            # Multiple wave frequencies for complex texture
            wave1 = sin(t * wave_count * pi * 2) * wave_amplitude
            wave2 = sin(t * wave_count * 1.5 * pi * 2) * wave_amplitude * 0.5
            combined_wave = wave1 + wave2
            
            # Volume and lift
            volume = base_curve * volume_factor * height
            
            # Texture variation (reduced to avoid chaotic spikes)
            texture = rng.uniform(-0.02, 0.02) * height
            
            y = cy + height * base_curve + combined_wave + volume + texture
            vertices.append(FaceVertex(name=f"hair_{vertex_idx}", x=x, y=y, z=cz))
            vertices.append(FaceVertex(name=f"hair_outline_{vertex_idx}", x=x, y=y - height * 0.08, z=cz))
            vertex_idx += 1
        
        # Second layer (depth)
        layer2_segments = self.segments // 2
        for i in range(layer2_segments + 1):
            t = i / layer2_segments
            x = cx + (t - 0.5) * width + rng.uniform(-0.03, 0.03)
            normalized_x = (t - 0.5) * 2
            base_curve = cos(normalized_x * pi / 2)
            wave = sin(t * wave_count * pi * 2) * wave_amplitude * 0.7
            volume = base_curve * volume_factor * height * 0.8
            y = cy + height * base_curve + wave + volume - height * 0.12
            vertices.append(FaceVertex(name=f"hair_layer2_{vertex_idx}", x=x, y=y, z=cz))
            vertex_idx += 1
        
        # Add curl/swirl elements (small circular patterns)
        curl_count = rng.randint(2, 4)
        for curl_idx in range(curl_count):
            curl_x = cx + rng.uniform(-width * 0.3, width * 0.3)
            curl_y_base = cy + height * rng.uniform(0.3, 0.8)
            curl_radius = height * rng.uniform(0.08, 0.15)
            curl_points = rng.randint(12, 20)  # Doubled
            
            for p in range(curl_points):
                angle = (p / curl_points) * pi * 2
                curl_x_pos = curl_x + cos(angle) * curl_radius
                curl_y_pos = curl_y_base + sin(angle) * curl_radius * 0.6  # Flattened ellipse
                vertices.append(FaceVertex(
                    name=f"hair_curl{curl_idx}_{vertex_idx}",
                    x=curl_x_pos,
                    y=curl_y_pos,
                    z=cz
                ))
                vertex_idx += 1
        
        # Add bangs/front strands (if complexity allows)
        if rng.random() > 0.3:
            bang_count = rng.randint(3, 6)
            for bang_idx in range(bang_count):
                t = rng.uniform(0.3, 0.7)  # Center area
                x = cx + (t - 0.5) * width
                normalized_x = (t - 0.5) * 2
                base_y = cy + height * cos(normalized_x * pi / 2)
                
                # Strand curves downward
                strand_length = height * rng.uniform(0.15, 0.25)
                strand_points = rng.randint(6, 10)  # Doubled
                for p in range(strand_points):
                    strand_t = p / strand_points
                    strand_x = x + rng.uniform(-0.02, 0.02)
                    # Curve downward with slight wave
                    strand_y = base_y - strand_length * strand_t + sin(strand_t * pi * 2) * 0.02
                    vertices.append(FaceVertex(
                        name=f"hair_bang{bang_idx}_{vertex_idx}",
                        x=strand_x,
                        y=strand_y,
                        z=cz
                    ))
                    vertex_idx += 1
        
        return vertices
    
    def generate_edges(
        self,
        vertices: List[FaceVertex],
    ) -> List[Tuple[str, str]]:
        edges: List[Tuple[str, str]] = []
        
        # Separate vertices by type
        # Main hairline: "hair_0", "hair_1", etc. (simple numeric suffix)
        def _is_main_hair(v: FaceVertex) -> bool:
            if not v.name.startswith("hair_"):
                return False
            if any(keyword in v.name for keyword in ["layer2", "curl", "bang", "outline"]):
                return False
            parts = v.name.split("_")
            return len(parts) == 2 and parts[1].isdigit()

        main_hairline = [v for v in vertices if _is_main_hair(v)]
        outline = [v for v in vertices if v.name.startswith("hair_outline_")]
        layer2 = [v for v in vertices if "layer2" in v.name]
        curls = {}  # Group by curl index
        bangs = {}  # Group by bang index
        
        for v in vertices:
            if "curl" in v.name:
                # Extract curl index: "hair_curl0_123" -> "0"
                parts = v.name.split("_")
                for i, part in enumerate(parts):
                    if part.startswith("curl"):
                        curl_idx = part[4:]  # "curl0" -> "0"
                        if curl_idx not in curls:
                            curls[curl_idx] = []
                        curls[curl_idx].append(v)
                        break
            elif "bang" in v.name:
                # Extract bang index: "hair_bang0_123" -> "0"
                parts = v.name.split("_")
                for i, part in enumerate(parts):
                    if part.startswith("bang"):
                        bang_idx = part[4:]  # "bang0" -> "0"
                        if bang_idx not in bangs:
                            bangs[bang_idx] = []
                        bangs[bang_idx].append(v)
                        break
        
        # Connect main hairline
        if main_hairline:
            sorted_main = sorted(main_hairline, key=lambda v: int(v.name.split("_")[-1]))
            for i in range(len(sorted_main) - 1):
                edges.append((sorted_main[i].name, sorted_main[i + 1].name))

        # Connect outline hairline (adds visual weight)
        if outline:
            sorted_outline = sorted(outline, key=lambda v: int(v.name.split("_")[-1]))
            for i in range(len(sorted_outline) - 1):
                edges.append((sorted_outline[i].name, sorted_outline[i + 1].name))
            # Stitch outline to main at ends (keeps it reading as one band)
            if main_hairline and sorted_main and sorted_outline:
                edges.append((sorted_outline[0].name, sorted_main[0].name))
                edges.append((sorted_outline[-1].name, sorted_main[-1].name))
        
        # Connect layer 2
        if layer2:
            sorted_layer2 = sorted(layer2, key=lambda v: int(v.name.split("_")[-1]))
            for i in range(len(sorted_layer2) - 1):
                edges.append((sorted_layer2[i].name, sorted_layer2[i + 1].name))
            
            # Connect layer 2 to main hairline (radial connections)
            for layer_v in sorted_layer2[::2]:  # Every other point
                # Find nearest main hairline point
                min_dist = float('inf')
                nearest_main = None
                for main_v in sorted_main:
                    dist = abs(main_v.x - layer_v.x)
                    if dist < min_dist:
                        min_dist = dist
                        nearest_main = main_v
                if nearest_main:
                    edges.append((layer_v.name, nearest_main.name))
        
        # Connect curls (circular patterns)
        for curl_idx, curl_vertices in curls.items():
            sorted_curl = sorted(curl_vertices, key=lambda v: int(v.name.split("_")[-1]))
            for i in range(len(sorted_curl)):
                next_i = (i + 1) % len(sorted_curl)
                edges.append((sorted_curl[i].name, sorted_curl[next_i].name))
            
            # Connect curl to nearest main hairline point
            if sorted_curl and sorted_main:
                curl_center = sorted_curl[len(sorted_curl) // 2]
                min_dist = float('inf')
                nearest_main = None
                for main_v in sorted_main:
                    dist = abs(main_v.x - curl_center.x)
                    if dist < min_dist:
                        min_dist = dist
                        nearest_main = main_v
                if nearest_main:
                    edges.append((curl_center.name, nearest_main.name))
        
        # Connect bangs (strands)
        for bang_idx, bang_vertices in bangs.items():
            sorted_bang = sorted(bang_vertices, key=lambda v: int(v.name.split("_")[-1]))
            for i in range(len(sorted_bang) - 1):
                edges.append((sorted_bang[i].name, sorted_bang[i + 1].name))
            
            # Connect bang to main hairline
            if sorted_bang and sorted_main:
                bang_top = sorted_bang[0]  # Top of strand
                min_dist = float('inf')
                nearest_main = None
                for main_v in sorted_main:
                    dist = abs(main_v.x - bang_top.x)
                    if dist < min_dist:
                        min_dist = dist
                        nearest_main = main_v
                if nearest_main:
                    edges.append((bang_top.name, nearest_main.name))
        
        return edges

