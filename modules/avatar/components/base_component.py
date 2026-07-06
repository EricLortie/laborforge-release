"""
Base Component Infrastructure

Abstract base class for all facial components, with supporting dataclasses and protocols.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Tuple, Protocol


@dataclass
class FaceVertex:
    """A single vertex in a wireframe face."""
    name: str
    x: float
    y: float
    z: float = 0.0


@dataclass
class AnchorPoint:
    """Base anchor point definition with jitter range."""
    name: str
    base: tuple[float, float, float]
    jitter: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation_deg: float = 0.0  # Optional, for tilted features later


@dataclass
class AnchorInstance:
    """An instantiated anchor point with final position."""
    name: str
    position: tuple[float, float, float]
    rotation_deg: float = 0.0  # Optional


class RNG(Protocol):
    """Protocol so we can use random.Random or a stub in tests."""
    def random(self) -> float: ...
    def uniform(self, a: float, b: float) -> float: ...


class FaceComponent(ABC):
    """Abstract base for all facial components."""
    
    @abstractmethod
    def get_name(self) -> str:
        """Logical name for the component (e.g. 'eye', 'mouth')."""
        raise NotImplementedError
    
    @abstractmethod
    def generate_vertices(
        self,
        anchor: AnchorInstance,
        scale: float,
        rng: RNG,
        style_seed: int | None = None,
    ) -> List[FaceVertex]:
        """Generate vertices in world space, named consistently."""
        raise NotImplementedError
    
    @abstractmethod
    def generate_edges(
        self,
        vertices: List[FaceVertex],
    ) -> List[Tuple[str, str]]:
        """Generate edges between vertices by name."""
        raise NotImplementedError

