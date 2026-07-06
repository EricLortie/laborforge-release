#!/usr/bin/env python3
"""
Create Wireframe Avatar for Agent

Usage:
    docker exec -it api-1 python scripts/create_wireframe_avatar.py <agent_id> <ecosystem_id> [seed]

Example:
    docker exec -it api-1 python scripts/create_wireframe_avatar.py 3 1 12345
"""

import sys
from modules.database import SessionLocal
from modules.models import Agent, AgentAvatar
from modules.services.wireframe_face_service import generate_random_face

def create_wireframe_avatar(agent_id: int, ecosystem_id: int, seed: int = None):
    """Create a wireframe avatar for an agent."""
    db = SessionLocal()
    try:
        # Verify agent exists
        agent = db.query(Agent).filter(
            Agent.id == agent_id,
            Agent.ecosystem_id == ecosystem_id
        ).first()
        
        if not agent:
            raise ValueError(f"Agent {agent_id} not found in ecosystem {ecosystem_id}")
        
        print(f"Generating wireframe face for agent {agent_id}...")
        
        # Generate wireframe face
        face_def = generate_random_face(seed=seed)
        
        # Convert to dict format for storage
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
        
        print(f"Generated face with {len(face_def.vertices)} vertices and {len(face_def.edges)} edges")
        print(f"Identity seed: {face_def.identity_seed}")
        
        # Deactivate existing avatars
        existing = db.query(AgentAvatar).filter(
            AgentAvatar.agent_id == agent_id,
            AgentAvatar.is_active == True
        ).all()
        
        if existing:
            for av in existing:
                av.is_active = False
            print(f"Deactivated {len(existing)} existing avatar(s)")
        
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
        
        print(f"✅ Wireframe avatar created successfully!")
        print(f"   Avatar ID: {avatar.id}")
        print(f"   Agent {agent_id} avatar enabled: {agent.avatar_enabled}")
        return avatar
        
    except Exception as e:
        db.rollback()
        print(f"❌ Error creating wireframe avatar: {e}")
        raise
    finally:
        db.close()

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python create_wireframe_avatar.py <agent_id> <ecosystem_id> [seed]")
        sys.exit(1)
    
    agent_id = int(sys.argv[1])
    ecosystem_id = int(sys.argv[2])
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else None
    
    create_wireframe_avatar(agent_id, ecosystem_id, seed)

