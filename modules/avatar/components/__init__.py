"""
Avatar Component System

Modular components for generating wireframe face features.
"""

from .base_component import (
    FaceComponent,
    FaceVertex,
    AnchorPoint,
    AnchorInstance,
    RNG,
)
from .eye_component import EyeComponent
from .mouth_component import MouthComponent
from .nose_component import NoseComponent
from .head_component import HeadComponent
from .eyebrow_component import EyebrowComponent
from .hair_component import HairComponent
from .ear_component import EarComponent
from .glasses_component import GlassesComponent
from .facial_hair_component import FacialHairComponent
from .marking_component import MarkingComponent
from .component_composer import compose_face, FaceDefinition as ComposedFaceDefinition

__all__ = [
    "FaceComponent",
    "FaceVertex",
    "AnchorPoint",
    "AnchorInstance",
    "RNG",
    "EyeComponent",
    "MouthComponent",
    "NoseComponent",
    "HeadComponent",
    "EyebrowComponent",
    "HairComponent",
    "EarComponent",
    "GlassesComponent",
    "FacialHairComponent",
    "MarkingComponent",
    "compose_face",
    "ComposedFaceDefinition",
]

