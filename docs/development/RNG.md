# Seeded Random Number Generation for Wireframe Faces

## Overview

The wireframe face generation system uses seeded random number generation to create procedurally varied faces while maintaining reproducibility. This document explains the approach and why it's implemented this way.

## Why Seeded RNG?

1. **Reproducibility**: Given the same seed, the same face will be generated
2. **Debugging**: We can reproduce specific faces for testing and debugging
3. **Deterministic Generation**: Backend generates once, stores full definition; frontend just renders

## Implementation

### Backend (Python)

The backend uses Python's built-in `random` module with seed control:

```python
import random

def generate_random_face(seed: Optional[int] = None) -> FaceDefinition:
    if seed is not None:
        random.seed(seed)
    else:
        seed = random.randint(0, 2**31 - 1)
        random.seed(seed)
    # ... generate face ...
```

### Frontend (TypeScript)

**Important**: The frontend does NOT re-implement seeded RNG. The backend generates the face once and stores the complete `face_definition` with final vertex positions. The frontend simply reads and renders.

If deterministic regeneration is needed in multiple services (Python and TypeScript), we would standardize on a tiny seeded RNG like Mulberry32, but this is not currently needed.

## Storage Strategy

- **Backend generates once**: `generate_random_face(seed)` creates complete face definition
- **Stores full definition**: `face_definition` in `avatar_config` contains all final vertex positions
- **Frontend reads only**: No regeneration, just rendering
- **Seed for reference**: `identity_seed` stored for debugging/reproducibility, not for regeneration

## Why Not Re-implement in Frontend?

1. **Simplicity**: Frontend doesn't need to know about RNG implementation
2. **Consistency**: Single source of truth (backend generation)
3. **Performance**: No need to run RNG on every render
4. **Maintenance**: One implementation to maintain

## Future Considerations

If we need deterministic regeneration in both Python and TypeScript (e.g., for agent tooling that runs in both environments), we would:

1. Standardize on Mulberry32 or similar lightweight seeded RNG
2. Document the algorithm in this file
3. Implement in both languages
4. Add tests to ensure identical output for same seed

**Current Status**: Not needed. Backend generates once, frontend renders.

