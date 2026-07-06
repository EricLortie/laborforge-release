# Wireframe Avatar Configuration Guide

## Overview

Wireframe avatars are procedural 3D wireframe face representations that can be configured for agents. Currently, wireframe avatars can be created via API calls. A UI for this will be added in a future update.

## Creating a Wireframe Avatar via API

### Method 1: Direct API Call

Use the `/api/avatars/agents/{agent_id}/avatar` endpoint to create a wireframe avatar:

```python
import requests

# Generate a wireframe face
from modules.services.wireframe_face_service import generate_random_face

# Generate the face definition
face_def = generate_random_face(seed=12345)  # Optional seed for reproducibility

# Convert to dict format
face_definition = {
    "vertices": [
        {
            "name": v.name,
            "base": list(v.base),
            "noise": list(v.noise),
            "position": list(v.position)
        }
        for v in face_def.vertices
    ],
    "edges": [list(e) for e in face_def.edges],
    "identity_seed": face_def.identity_seed
}

# Create avatar via API
response = requests.post(
    f"https://laborforge.local:8081/api/avatars/agents/{agent_id}/avatar",
    json={
        "agent_id": agent_id,
        "model_url": "",  # Not needed for wireframe
        "design_type": "wireframe",
        "avatar_config": {
            "avatar_type": "wireframe",
            "face_definition": face_definition
        }
    },
    params={"ecosystem_id": ecosystem_id},
    headers={"Authorization": f"Bearer {token}"}
)
```

### Method 2: Using Python Script

Create a script to generate and save wireframe avatars:

```python
# scripts/create_wireframe_avatar.py
from modules.database import SessionLocal
from modules.models import Agent, AgentAvatar
from modules.services.wireframe_face_service import generate_random_face

def create_wireframe_avatar(agent_id: int, ecosystem_id: int, seed: int = None):
    db = SessionLocal()
    try:
        # Verify agent exists
        agent = db.query(Agent).filter(
            Agent.id == agent_id,
            Agent.ecosystem_id == ecosystem_id
        ).first()
        
        if not agent:
            raise ValueError(f"Agent {agent_id} not found in ecosystem {ecosystem_id}")
        
        # Generate wireframe face
        face_def = generate_random_face(seed=seed)
        
        # Convert to dict
        face_definition = {
            "vertices": [
                {
                    "name": v.name,
                    "base": list(v.base),
                    "noise": list(v.noise),
                    "position": list(v.position)
                }
                for v in face_def.vertices
            ],
            "edges": [list(e) for e in face_def.edges],
            "identity_seed": face_def.identity_seed
        }
        
        # Deactivate existing avatars
        db.query(AgentAvatar).filter(
            AgentAvatar.agent_id == agent_id,
            AgentAvatar.is_active == True
        ).update({"is_active": False})
        
        # Create new wireframe avatar
        avatar = AgentAvatar(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            avatar_type="wireframe",
            model_url="",  # Not needed for wireframe
            design_type="wireframe",
            designed_by_agent=False,
            avatar_config={
                "avatar_type": "wireframe",
                "face_definition": face_definition
            },
            is_active=True,
            processing_status="ready"
        )
        
        db.add(avatar)
        db.commit()
        db.refresh(avatar)
        
        # Enable avatar on agent
        agent.avatar_enabled = True
        db.commit()
        
        print(f"Wireframe avatar created for agent {agent_id}")
        return avatar
        
    finally:
        db.close()

if __name__ == "__main__":
    import sys
    agent_id = int(sys.argv[1])
    ecosystem_id = int(sys.argv[2])
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else None
    create_wireframe_avatar(agent_id, ecosystem_id, seed)
```

**Usage:**
```bash
docker exec -it api-1 python scripts/create_wireframe_avatar.py <agent_id> <ecosystem_id> [seed]
```

## Agent Self-Design (Future)

The agent self-design workflow (`design_my_avatar` tool) currently only supports sprite avatars. To enable wireframe generation via agent self-design, the `SpriteAvatarService` would need to be extended to support wireframe avatar type.

## UI Configuration (Planned)

A UI for configuring wireframe avatars will be added to the agent edit form in a future update. This will allow:
- Generating wireframe faces with custom seeds
- Previewing wireframe faces
- Adjusting wireframe parameters
- Enabling/disabling wireframe avatars

## Current Status

- ✅ Backend wireframe generation service (`wireframe_face_service.py`)
- ✅ API endpoint supports wireframe avatars
- ✅ Frontend wireframe rendering (`WireframeAvatarCanvas.tsx`)
- ❌ UI for creating/configuring wireframe avatars (planned)
- ❌ Agent self-design for wireframe (planned)

