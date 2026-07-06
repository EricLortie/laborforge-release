"""
Anchor Point System

Defines anchor points for component placement and generates instances with jitter.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

from .components.base_component import AnchorPoint, AnchorInstance, RNG


# Base anchor definitions (normalized face space)
BASE_ANCHORS: Dict[str, AnchorPoint] = {
    "eye_left": AnchorPoint(
        name="eye_left",
        base=(-0.35, 0.25, 0.0),
        jitter=(0.05, 0.05, 0.0),
    ),
    "eye_right": AnchorPoint(
        name="eye_right",
        base=(0.35, 0.25, 0.0),
        jitter=(0.05, 0.05, 0.0),
    ),
    "mouth_center": AnchorPoint(
        name="mouth_center",
        base=(0.0, -0.3, 0.0),
        jitter=(0.05, 0.03, 0.0),
    ),
    "nose_base": AnchorPoint(
        name="nose_base",
        base=(0.0, 0.0, 0.0),
        jitter=(0.03, 0.03, 0.0),
    ),
    "head_center": AnchorPoint(
        name="head_center",
        base=(0.0, 0.1, 0.0),
        jitter=(0.0, 0.0, 0.0),
    ),
    "brow_left": AnchorPoint(
        name="brow_left",
        base=(-0.3, 0.4, 0.0),
        jitter=(0.04, 0.04, 0.0),
    ),
    "brow_right": AnchorPoint(
        name="brow_right",
        base=(0.3, 0.4, 0.0),
        jitter=(0.04, 0.04, 0.0),
    ),
    "hair_top": AnchorPoint(
        name="hair_top",
        base=(0.0, 0.7, 0.0),
        jitter=(0.08, 0.05, 0.0),
    ),
    # Additional anchors for expanded “character creator” features
    "ear_left": AnchorPoint(
        name="ear_left",
        base=(-0.65, 0.1, 0.0),
        jitter=(0.03, 0.05, 0.0),
    ),
    "ear_right": AnchorPoint(
        name="ear_right",
        base=(0.65, 0.1, 0.0),
        jitter=(0.03, 0.05, 0.0),
    ),
    "glasses_center": AnchorPoint(
        name="glasses_center",
        base=(0.0, 0.25, 0.0),
        jitter=(0.02, 0.02, 0.0),
    ),
    "beard_center": AnchorPoint(
        name="beard_center",
        base=(0.0, -0.55, 0.0),
        jitter=(0.03, 0.03, 0.0),
    ),
    "marking_center": AnchorPoint(
        name="marking_center",
        base=(0.0, 0.1, 0.0),
        jitter=(0.10, 0.10, 0.0),
    ),
}


def generate_anchor_instances(rng: RNG) -> Dict[str, AnchorInstance]:
    """Generate a set of anchors with jitter applied."""
    instances: Dict[str, AnchorInstance] = {}
    
    for name, ap in BASE_ANCHORS.items():
        bx, by, bz = ap.base
        jx, jy, jz = ap.jitter
        
        x = bx + rng.uniform(-jx, jx)
        y = by + rng.uniform(-jy, jy)
        z = bz + rng.uniform(-jz, jz)
        
        # rotation_deg kept at 0 for now; can use later for stylization
        instances[name] = AnchorInstance(
            name=name,
            position=(x, y, z),
            rotation_deg=0.0,
        )

    # Derived anchors (reduce drift between related features):
    # - glasses_center follows the eye line but stays aligned to the nose bridge.
    try:
        elx, ely, elz = instances["eye_left"].position
        erx, ery, erz = instances["eye_right"].position
        nx, ny, nz = instances["nose_base"].position
        # Eye-line center + tiny jitter, but x is nose-aligned so glasses sit on the bridge.
        cx = nx + rng.uniform(-0.01, 0.01)
        cy = ((ely + ery) / 2.0) + rng.uniform(-0.015, 0.015)
        instances["glasses_center"] = AnchorInstance(
            name="glasses_center",
            position=(cx, cy, nz),
            rotation_deg=0.0,
        )
    except Exception:
        # If anything is missing, fall back to the base anchor generated above.
        pass

    return instances






















