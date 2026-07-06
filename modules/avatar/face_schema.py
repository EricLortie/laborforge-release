"""
Face Definition Schema - Thin Wrapper

Loads face_schema.json (source of truth) and provides typed validation helpers.
"""

import json
from pathlib import Path
from typing import Dict, Any, Optional
from dataclasses import dataclass

try:
    import jsonschema  # type: ignore
except Exception:  # pragma: no cover
    jsonschema = None  # type: ignore


# Load the JSON schema (source of truth)
_SCHEMA_DIR = Path(__file__).parent
_SCHEMA_FILE = _SCHEMA_DIR / "face_schema.json"

def _load_face_schema() -> Dict[str, Any]:
    """
    Load face_schema.json if present.

    This project historically referenced a JSON schema file, but deployments may omit it.
    We fall back to a permissive schema to avoid import-time crashes.
    """
    if _SCHEMA_FILE.exists():
        with open(_SCHEMA_FILE, "r") as f:
            return json.load(f)
    # Minimal permissive schema: vertices + edges required, optional identity_seed/metadata.
    return {
        "type": "object",
        "required": ["vertices", "edges"],
        "properties": {
            "vertices": {"type": "array"},
            "edges": {"type": "array"},
            "identity_seed": {"type": ["integer", "null"]},
            "metadata": {"type": ["object", "null"]},
        },
        "additionalProperties": True,
    }


FACE_SCHEMA = _load_face_schema()


@dataclass
class FaceVertex:
    """Represents a single vertex in a wireframe face."""
    name: str
    base: tuple[float, float, float]
    noise: tuple[float, float, float]
    position: tuple[float, float, float]  # Final position after randomization
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'FaceVertex':
        """Create FaceVertex from dictionary."""
        return cls(
            name=data['name'],
            base=tuple(data['base']),
            noise=tuple(data['noise']),
            position=tuple(data.get('position', data['base']))  # Default to base if position not set
        )
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert FaceVertex to dictionary."""
        return {
            'name': self.name,
            'base': list(self.base),
            'noise': list(self.noise),
            'position': list(self.position)
        }


@dataclass
class FaceDefinition:
    """Complete wireframe face definition with vertices and edges."""
    vertices: list[FaceVertex]
    edges: list[tuple[str, str]]
    identity_seed: Optional[int] = None  # For reference/repro/debug only
    metadata: Optional[Dict[str, Any]] = None  # Optional generator metadata (detail level, features, etc.)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'FaceDefinition':
        """Create FaceDefinition from dictionary."""
        return cls(
            vertices=[FaceVertex.from_dict(v) for v in data['vertices']],
            edges=[tuple(e) for e in data['edges']],
            identity_seed=data.get('identity_seed'),
            metadata=data.get('metadata') if isinstance(data.get('metadata'), dict) else None
        )
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert FaceDefinition to dictionary."""
        result = {
            'vertices': [v.to_dict() for v in self.vertices],
            'edges': [list(e) for e in self.edges]
        }
        if self.identity_seed is not None:
            result['identity_seed'] = self.identity_seed
        if self.metadata is not None:
            result['metadata'] = self.metadata
        return result


def validate_face_definition(face_dict: Dict[str, Any]) -> FaceDefinition:
    """
    Validate a face definition dictionary against the JSON schema.
    
    Args:
        face_dict: Dictionary containing face definition
        
    Returns:
        FaceDefinition: Validated and typed face definition
        
    Raises:
        jsonschema.ValidationError: If validation fails
        ValueError: If face_dict is invalid
    """
    # Validate against JSON schema (if available)
    if jsonschema is not None:
        jsonschema.validate(instance=face_dict, schema=FACE_SCHEMA)
    
    # Convert to typed dataclass
    return FaceDefinition.from_dict(face_dict)


def load_base_face() -> Dict[str, Any]:
    """Load the canonical base face definition."""
    base_face_file = _SCHEMA_DIR / "base_face.json"
    if not base_face_file.exists():
        raise FileNotFoundError(
            f"Base face definition file not found at {base_face_file}. "
            "This deployment uses component-based generation and does not require base_face.json."
        )
    with open(base_face_file, 'r') as f:
        return json.load(f)

