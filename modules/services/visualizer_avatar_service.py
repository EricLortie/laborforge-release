"""
Visualizer Avatar Generation Service

Generates random audio visualizer configurations for agent avatars.
Uses seed-based randomization for reproducibility.

Supports all visualizer types:
- bars: Classic equalizer bars
- waveform: Oscilloscope-style waveform
- radial: Circular/radial bars
- particles: Reactive particle system
- orb: Pulsing energy orb
- neural: AI-themed node network
- spectrum: Gradient spectrum display
- blocks: Grid of reactive blocks
"""

import random
from typing import Optional, Dict, Any, List

# Visualizer types and their weights for random selection
VISUALIZER_TYPES = [
    ("orb", 20),       # AI-themed, very popular
    ("neural", 18),    # AI-themed node network
    ("radial", 15),    # Visually striking
    ("bars", 12),      # Classic look
    ("particles", 12), # Dynamic
    ("spectrum", 10),  # Gradient display
    ("waveform", 8),   # Simple but effective
    ("blocks", 5),     # Grid style
]

# Color schemes and their weights
COLOR_SCHEMES = [
    ("neon_green", 15),   # Classic AI green
    ("cyberpunk", 18),    # Popular aesthetic
    ("ocean", 12),        # Calming blue
    ("fire", 10),         # Warm orange/red
    ("ice", 10),          # Cool blue/white
    ("monochrome", 8),    # Minimalist
    ("sunset", 8),        # Warm gradient
    ("rainbow", 5),       # Colorful
]

# Reactivity levels and weights
REACTIVITY_LEVELS = [
    ("subtle", 15),
    ("normal", 50),
    ("intense", 30),
    ("chaotic", 5),
]

# Color palettes for each scheme
COLOR_PALETTES: Dict[str, Dict[str, str]] = {
    "neon_green": {
        "primary": "#00ff00",
        "secondary": "#00ff88",
        "accent": "#00ffcc",
        "background": "#000000",
        "glow_color": "#00ff44",
    },
    "cyberpunk": {
        "primary": "#ff00ff",
        "secondary": "#00ffff",
        "accent": "#ff0088",
        "background": "#0a0010",
        "glow_color": "#ff00aa",
    },
    "ocean": {
        "primary": "#0088ff",
        "secondary": "#00ccff",
        "accent": "#00ffcc",
        "background": "#000820",
        "glow_color": "#0066ff",
    },
    "fire": {
        "primary": "#ff4400",
        "secondary": "#ff8800",
        "accent": "#ffcc00",
        "background": "#100500",
        "glow_color": "#ff6600",
    },
    "ice": {
        "primary": "#aaccff",
        "secondary": "#88ddff",
        "accent": "#ffffff",
        "background": "#001020",
        "glow_color": "#66aaff",
    },
    "monochrome": {
        "primary": "#ffffff",
        "secondary": "#cccccc",
        "accent": "#888888",
        "background": "#000000",
        "glow_color": "#aaaaaa",
    },
    "sunset": {
        "primary": "#ff6644",
        "secondary": "#ff9944",
        "accent": "#ffcc66",
        "background": "#100805",
        "glow_color": "#ff7744",
    },
    "rainbow": {
        "primary": "#ff0000",
        "secondary": "#00ff00",
        "accent": "#0000ff",
        "background": "#050505",
        "glow_color": "#ff00ff",
    },
}


def _weighted_choice(choices: List[tuple], rng: random.Random) -> str:
    """Select from weighted choices using the provided RNG."""
    total = sum(weight for _, weight in choices)
    r = rng.uniform(0, total)
    cumulative = 0
    for value, weight in choices:
        cumulative += weight
        if r <= cumulative:
            return value
    return choices[0][0]


def generate_random_visualizer_config(
    seed: Optional[int] = None,
    visualizer_type: Optional[str] = None,
    color_scheme: Optional[str] = None,
    style_preferences: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Generate a random visualizer configuration.

    Args:
        seed: Random seed for reproducibility. If None, uses random seed.
        visualizer_type: Force a specific visualizer type. If None, randomly selected.
        color_scheme: Force a specific color scheme. If None, randomly selected.
        style_preferences: Optional style hints that influence selection.

    Returns:
        Complete visualizer configuration dict.
    """
    rng = random.Random(seed)

    # Select visualizer type
    if visualizer_type and visualizer_type in [t for t, _ in VISUALIZER_TYPES]:
        vis_type = visualizer_type
    else:
        vis_type = _weighted_choice(VISUALIZER_TYPES, rng)

    # Select color scheme (style_preferences can influence this)
    if color_scheme and color_scheme in COLOR_PALETTES:
        scheme = color_scheme
    else:
        # Check style preferences for color hints
        scheme = None
        if style_preferences:
            prefs_lower = [p.lower() for p in style_preferences]
            for pref in prefs_lower:
                if "green" in pref or "neon" in pref:
                    scheme = "neon_green"
                    break
                elif "cyber" in pref or "pink" in pref or "magenta" in pref:
                    scheme = "cyberpunk"
                    break
                elif "blue" in pref or "ocean" in pref or "teal" in pref:
                    scheme = "ocean"
                    break
                elif "fire" in pref or "orange" in pref or "warm" in pref:
                    scheme = "fire"
                    break
                elif "ice" in pref or "cold" in pref or "frost" in pref:
                    scheme = "ice"
                    break
                elif "mono" in pref or "minimal" in pref:
                    scheme = "monochrome"
                    break
                elif "sunset" in pref or "coral" in pref:
                    scheme = "sunset"
                    break

        if not scheme:
            scheme = _weighted_choice(COLOR_SCHEMES, rng)

    # Select reactivity
    reactivity = _weighted_choice(REACTIVITY_LEVELS, rng)

    # Get color palette
    palette = COLOR_PALETTES.get(scheme, COLOR_PALETTES["neon_green"])

    # Build base config
    config: Dict[str, Any] = {
        "name": f"Generated {vis_type.title()} Visualizer",
        "type": vis_type,
        "enabled": True,
        "width": 400,
        "height": 300,
        "fps": 60,
        "reactivity": reactivity,
        "fft_size": rng.choice([128, 256, 512]),
        "smoothing_time": round(rng.uniform(0.6, 0.9), 2),
        "min_decibels": -90,
        "max_decibels": -10,
        "colors": {
            "scheme": scheme,
            **palette,
            "glow_intensity": round(rng.uniform(0.3, 0.8), 2),
        },
    }

    # Add type-specific configuration
    type_config = _generate_type_config(vis_type, rng)
    config[vis_type] = type_config

    return config


def _generate_type_config(vis_type: str, rng: random.Random) -> Dict[str, Any]:
    """Generate type-specific configuration with randomized values."""

    if vis_type == "bars":
        return {
            "bar_count": rng.choice([16, 24, 32, 48, 64]),
            "bar_width": round(rng.uniform(0.6, 0.9), 2),
            "bar_spacing": round(rng.uniform(0.1, 0.3), 2),
            "bar_radius": round(rng.uniform(0, 0.5), 2),
            "mirror": rng.choice([True, False]),
            "symmetrical": rng.choice([True, False]),
            "smoothing": round(rng.uniform(0.5, 0.9), 2),
            "min_height": 0.02,
        }

    elif vis_type == "waveform":
        return {
            "line_width": rng.choice([1.5, 2, 2.5, 3]),
            "samples": rng.choice([64, 128, 256]),
            "fill": rng.choice([True, True, False]),  # Bias toward fill
            "fill_opacity": round(rng.uniform(0.2, 0.5), 2),
            "smoothing": round(rng.uniform(0.3, 0.7), 2),
            "centered": True,
        }

    elif vis_type == "radial":
        return {
            "bar_count": rng.choice([32, 48, 64, 96]),
            "inner_radius": round(rng.uniform(0.2, 0.4), 2),
            "outer_radius": round(rng.uniform(0.8, 0.95), 2),
            "rotation_speed": round(rng.uniform(-0.5, 0.5), 2),
            "mirror": rng.choice([True, False]),
            "glow": True,
        }

    elif vis_type == "particles":
        return {
            "particle_count": rng.choice([50, 75, 100, 150]),
            "min_size": rng.choice([2, 3, 4]),
            "max_size": rng.choice([6, 8, 10, 12]),
            "speed_factor": round(rng.uniform(0.5, 1.5), 2),
            "spawn_rate": round(rng.uniform(0.3, 0.7), 2),
            "gravity": round(rng.uniform(-0.2, 0.2), 2),
            "trail_length": rng.choice([0, 3, 5, 8]),
            "connection_distance": rng.choice([0, 50, 80, 100]),
        }

    elif vis_type == "orb":
        return {
            "base_radius": round(rng.uniform(0.25, 0.4), 2),
            "pulse_intensity": round(rng.uniform(0.2, 0.5), 2),
            "distortion": round(rng.uniform(0.3, 0.7), 2),
            "layers": rng.choice([2, 3, 4, 5]),
            "inner_glow": True,
            "outer_rings": rng.choice([True, True, False]),  # Bias toward rings
            "noise_scale": round(rng.uniform(0.8, 1.5), 2),
        }

    elif vis_type == "neural":
        return {
            "node_count": rng.choice([15, 20, 25, 30]),
            "min_connections": rng.choice([2, 3]),
            "max_connections": rng.choice([4, 5, 6]),
            "node_size": rng.choice([6, 8, 10]),
            "pulse_nodes": True,
            "pulse_connections": True,
            "flow_particles": rng.choice([True, True, False]),  # Bias toward particles
            "layout": rng.choice(["force", "force", "circular"]),  # Bias toward force
        }

    elif vis_type == "spectrum":
        return {
            "segments": rng.choice([32, 48, 64, 96]),
            "height": round(rng.uniform(0.7, 1.0), 2),
            "peaks_enabled": rng.choice([True, True, False]),  # Bias toward peaks
            "peak_fall_speed": round(rng.uniform(0.01, 0.04), 3),
            "peak_hold_time": rng.choice([20, 30, 40]),
            "gradient": True,
        }

    elif vis_type == "blocks":
        return {
            "grid_cols": rng.choice([12, 16, 20, 24]),
            "grid_rows": rng.choice([6, 8, 10]),
            "gap": rng.choice([1, 2, 3]),
            "block_radius": rng.choice([1, 2, 3, 4]),
            "mode": rng.choice(["frequency", "frequency", "amplitude"]),  # Bias toward frequency
            "wave_effect": rng.choice([True, True, False]),  # Bias toward wave
        }

    # Default empty config
    return {}


def get_visualizer_type_for_style(style_preferences: Optional[List[str]]) -> Optional[str]:
    """
    Suggest a visualizer type based on style preferences.

    Args:
        style_preferences: List of style hints from YAML config.

    Returns:
        Suggested visualizer type or None for random selection.
    """
    if not style_preferences:
        return None

    prefs_lower = " ".join(style_preferences).lower()

    # Map style keywords to visualizer types
    if any(kw in prefs_lower for kw in ["neural", "network", "ai", "brain", "mind"]):
        return "neural"
    elif any(kw in prefs_lower for kw in ["orb", "energy", "pulse", "sphere"]):
        return "orb"
    elif any(kw in prefs_lower for kw in ["radial", "circular", "ring", "orbit"]):
        return "radial"
    elif any(kw in prefs_lower for kw in ["particle", "spark", "star", "dust"]):
        return "particles"
    elif any(kw in prefs_lower for kw in ["wave", "flow", "oscillate"]):
        return "waveform"
    elif any(kw in prefs_lower for kw in ["bar", "equalizer", "eq", "classic"]):
        return "bars"
    elif any(kw in prefs_lower for kw in ["spectrum", "gradient", "rainbow"]):
        return "spectrum"
    elif any(kw in prefs_lower for kw in ["block", "grid", "pixel", "matrix"]):
        return "blocks"

    return None
