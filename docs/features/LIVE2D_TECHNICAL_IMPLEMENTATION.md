# Live2D Avatar - Technical Implementation Guide

**Version**: 0.1.0  
**Last Updated**: 2025-10-30

---

## 🎨 Live2DAvatarCanvas Component

### Installation

```bash
# Frontend dependencies
docker exec -it frontend-1 npm install pixi.js@7.x
docker exec -it frontend-1 npm install pixi-live2d-display@0.5.0
docker exec -it frontend-1 npm install @types/pixi.js --save-dev
```

### Component Implementation

**File**: `frontend/src/components/avatar/Live2DAvatarCanvas.tsx`

```typescript
import React, { useEffect, useRef, useState } from 'react';
import { Box, CircularProgress, Alert } from '@mui/material';
import * as PIXI from 'pixi.js';
import { Live2DModel } from 'pixi-live2d-display';

// Extend window to include PIXI for pixi-live2d-display
if (typeof window !== 'undefined') {
  (window as any).PIXI = PIXI;
}

export interface AvatarConfig {
  model_url: string;
  texture_url?: string;
  expressions?: {
    [key: string]: string;
  };
  lip_sync?: {
    enabled: boolean;
    viseme_mapping: {
      [key: string]: string;
    };
    smoothing: number;
  };
  idle_animation?: {
    enabled: boolean;
    blink_interval_ms: number;
    breathing_speed: number;
  };
  position?: {
    x: number;
    y: number;
    scale: number;
  };
}

export interface Live2DAvatarCanvasProps {
  modelUrl: string;
  avatarConfig: AvatarConfig;
  audioElement?: HTMLAudioElement;
  expression?: string;
  width?: number;
  height?: number;
  onModelLoaded?: () => void;
  onError?: (error: Error) => void;
}

export default function Live2DAvatarCanvas({
  modelUrl,
  avatarConfig,
  audioElement,
  expression = 'neutral',
  width = 400,
  height = 500,
  onModelLoaded,
  onError
}: Live2DAvatarCanvasProps) {
  const canvasRef = useRef<HTMLDivElement>(null);
  const appRef = useRef<PIXI.Application | null>(null);
  const modelRef = useRef<Live2DModel | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const animationFrameRef = useRef<number | null>(null);
  
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastExpression, setLastExpression] = useState<string>('neutral');

  // Initialize PixiJS application
  useEffect(() => {
    if (!canvasRef.current) return;

    const app = new PIXI.Application({
      width,
      height,
      backgroundColor: 0xffffff,
      backgroundAlpha: 0,
      antialias: true,
      resolution: window.devicePixelRatio || 1,
      autoDensity: true
    });

    canvasRef.current.appendChild(app.view as HTMLCanvasElement);
    appRef.current = app;

    // Load Live2D model
    loadModel(app);

    return () => {
      if (animationFrameRef.current) {
        cancelAnimationFrame(animationFrameRef.current);
      }
      if (audioContextRef.current) {
        audioContextRef.current.close();
      }
      app.destroy(true, { children: true, texture: true, baseTexture: true });
    };
  }, [modelUrl]);

  // Handle audio element changes for lip-sync
  useEffect(() => {
    if (!audioElement || !avatarConfig.lip_sync?.enabled) return;

    setupAudioAnalysis(audioElement);

    return () => {
      if (animationFrameRef.current) {
        cancelAnimationFrame(animationFrameRef.current);
      }
    };
  }, [audioElement, avatarConfig.lip_sync?.enabled]);

  // Handle expression changes
  useEffect(() => {
    if (modelRef.current && expression !== lastExpression) {
      setExpression(expression);
      setLastExpression(expression);
    }
  }, [expression]);

  const loadModel = async (app: PIXI.Application) => {
    try {
      setLoading(true);
      setError(null);

      // Load Live2D model
      const model = await Live2DModel.from(modelUrl, {
        autoInteract: false // We'll handle interactions manually
      });

      modelRef.current = model;

      // Position and scale
      const pos = avatarConfig.position || { x: 0, y: 0, scale: 1.0 };
      model.x = width / 2 + pos.x;
      model.y = height / 2 + pos.y;
      model.scale.set(pos.scale);

      // Add to stage
      app.stage.addChild(model);

      // Set up idle animations
      if (avatarConfig.idle_animation?.enabled) {
        setupIdleAnimations(model);
      }

      setLoading(false);
      onModelLoaded?.();

    } catch (err) {
      const error = err as Error;
      console.error('Failed to load Live2D model:', error);
      setError(error.message);
      setLoading(false);
      onError?.(error);
    }
  };

  const setupIdleAnimations = (model: Live2DModel) => {
    const config = avatarConfig.idle_animation!;

    // Blinking
    const blinkInterval = setInterval(() => {
      if (model.internalModel) {
        // Trigger blink expression
        triggerBlink(model);
      }
    }, config.blink_interval_ms);

    // Breathing motion
    const breathingSpeed = config.breathing_speed;
    let breathingPhase = 0;

    const animateBreathing = () => {
      if (model.internalModel) {
        breathingPhase += 0.01 * breathingSpeed;
        const breathValue = Math.sin(breathingPhase) * 0.1;
        
        // Apply breathing motion to model
        model.scale.y = (avatarConfig.position?.scale || 1.0) + breathValue * 0.02;
      }
      
      animationFrameRef.current = requestAnimationFrame(animateBreathing);
    };

    animateBreathing();

    // Cleanup
    return () => {
      clearInterval(blinkInterval);
      if (animationFrameRef.current) {
        cancelAnimationFrame(animationFrameRef.current);
      }
    };
  };

  const triggerBlink = (model: Live2DModel) => {
    // Use Live2D's built-in eye blink if available
    if (model.internalModel.motionManager) {
      model.internalModel.motionManager.expressionManager?.setExpression('blink');
      
      // Reset after 200ms
      setTimeout(() => {
        model.internalModel.motionManager.expressionManager?.setExpression(lastExpression);
      }, 200);
    }
  };

  const setExpression = (expressionName: string) => {
    if (!modelRef.current) return;

    const model = modelRef.current;
    const expressionMap = avatarConfig.expressions || {};
    const live2dExpression = expressionMap[expressionName] || expressionName;

    if (model.internalModel.motionManager?.expressionManager) {
      model.internalModel.motionManager.expressionManager.setExpression(live2dExpression);
    }
  };

  const setupAudioAnalysis = (audio: HTMLAudioElement) => {
    // Create audio context and analyser
    const audioContext = new AudioContext();
    const source = audioContext.createMediaElementSource(audio);
    const analyser = audioContext.createAnalyser();
    
    analyser.fftSize = 256;
    source.connect(analyser);
    analyser.connect(audioContext.destination);

    audioContextRef.current = audioContext;
    analyserRef.current = analyser;

    // Start analyzing audio for lip-sync
    analyzeLipSync();
  };

  const analyzeLipSync = () => {
    if (!analyserRef.current || !modelRef.current) return;

    const analyser = analyserRef.current;
    const dataArray = new Uint8Array(analyser.frequencyBinCount);

    const updateLipSync = () => {
      analyser.getByteFrequencyData(dataArray);

      // Calculate average volume
      const average = dataArray.reduce((sum, value) => sum + value, 0) / dataArray.length;
      const normalizedVolume = average / 255;

      // Map volume to mouth opening
      if (modelRef.current?.internalModel) {
        const lipSyncMapping = avatarConfig.lip_sync?.viseme_mapping || {};
        const smoothing = avatarConfig.lip_sync?.smoothing || 0.3;

        // Simple volume-based mouth opening
        const mouthOpen = normalizedVolume * (1 - smoothing);
        
        // Set mouth parameter (assuming Live2D model has ParamMouthOpenY)
        if (modelRef.current.internalModel.coreModel) {
          const mouthParamIndex = modelRef.current.internalModel.coreModel.getParamIndex('ParamMouthOpenY');
          if (mouthParamIndex !== -1) {
            modelRef.current.internalModel.coreModel.setParamValue(mouthParamIndex, mouthOpen);
          }
        }
      }

      animationFrameRef.current = requestAnimationFrame(updateLipSync);
    };

    updateLipSync();
  };

  return (
    <Box
      ref={canvasRef}
      sx={{
        width,
        height,
        position: 'relative',
        overflow: 'hidden',
        borderRadius: 1,
        bgcolor: 'grey.100',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center'
      }}
    >
      {loading && (
        <Box sx={{ textAlign: 'center' }}>
          <CircularProgress />
          <Box sx={{ mt: 2 }}>Loading avatar...</Box>
        </Box>
      )}
      
      {error && (
        <Alert severity="error" sx={{ m: 2 }}>
          Failed to load avatar: {error}
        </Alert>
      )}
    </Box>
  );
}
```

---

## 🔌 Backend API Implementation

### Avatar Routes

**File**: `modules/api/agents_avatar.py`

```python
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, BackgroundTasks
from sqlalchemy.orm import Session
from typing import List, Optional
from pydantic import BaseModel
from modules.database import get_db
from modules.models import Agent, AgentAvatar, Ecosystem
from modules.services.avatar_self_design_service import AvatarSelfDesignService
from modules.services.storage_provider_factory import StorageProviderFactory
from modules.auth import get_current_user, User
import os
import json

router = APIRouter(prefix="/api/agents", tags=["agent_avatars"])


class AvatarConfigUpdate(BaseModel):
    """Avatar configuration update request."""
    avatar_config: dict
    is_active: Optional[bool] = None


class AvatarGenerationRequest(BaseModel):
    """AI avatar generation request."""
    generation_prompt: str
    provider: str = "stability_ai"
    style: str = "anime"
    include_agent_context: bool = True
    designed_by_agent: bool = False


class AgentSelfDesignRequest(BaseModel):
    """Agent self-design request."""
    conversation_id: Optional[int] = None
    use_persona: bool = True
    style_preferences: List[str] = ["anime", "professional", "friendly"]
    approval_required: bool = False


@router.get("/{agent_id}/avatar")
async def get_agent_avatar(
    agent_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get agent's active avatar configuration."""
    
    # Check agent exists and user has access
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    # Check ecosystem access
    if not await check_ecosystem_access(current_user.id, agent.ecosystem_id, db):
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Get active avatar
    avatar = db.query(AgentAvatar).filter(
        AgentAvatar.agent_id == agent_id,
        AgentAvatar.is_active == True
    ).first()
    
    if not avatar:
        return {
            "avatar_enabled": agent.avatar_enabled or False,
            "avatar_id": None,
            "message": "No active avatar configured"
        }
    
    return {
        "avatar_enabled": agent.avatar_enabled or False,
        "avatar_id": avatar.id,
        "model_url": avatar.model_url,
        "thumbnail_url": avatar.avatar_config.get("thumbnail_url"),
        "avatar_config": avatar.avatar_config,
        "processing_status": avatar.processing_status,
        "designed_by_agent": avatar.designed_by_agent
    }


@router.post("/{agent_id}/avatar/upload")
async def upload_avatar(
    agent_id: int,
    model_file: UploadFile = File(...),
    texture_files: List[UploadFile] = File(None),
    config: str = None,  # JSON string
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Upload custom Live2D model files."""
    
    # Validate access
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    if not await check_ecosystem_access(current_user.id, agent.ecosystem_id, db):
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Validate file
    if not model_file.filename.endswith('.json'):
        raise HTTPException(status_code=400, detail="Model file must be JSON")
    
    # Get storage provider
    storage = await StorageProviderFactory.get_provider(
        ecosystem_id=agent.ecosystem_id,
        db=db
    )
    
    # Upload files
    avatar_path = f"avatars/ecosystem-{agent.ecosystem_id}/agents/agent-{agent_id}"
    
    # Upload model.json
    model_url = await storage.upload_file(
        file=model_file.file,
        path=f"{avatar_path}/model.json",
        content_type="application/json"
    )
    
    # Upload textures
    texture_urls = []
    if texture_files:
        for texture_file in texture_files:
            texture_url = await storage.upload_file(
                file=texture_file.file,
                path=f"{avatar_path}/textures/{texture_file.filename}",
                content_type=texture_file.content_type
            )
            texture_urls.append(texture_url)
    
    # Parse config
    avatar_config = json.loads(config) if config else {}
    avatar_config['model_url'] = model_url
    avatar_config['texture_urls'] = texture_urls
    
    # Create avatar record
    avatar = AgentAvatar(
        agent_id=agent_id,
        ecosystem_id=agent.ecosystem_id,
        model_url=model_url,
        design_type='user_uploaded',
        avatar_config=avatar_config,
        processing_status='ready',
        created_by_user_id=current_user.id
    )
    
    db.add(avatar)
    db.commit()
    db.refresh(avatar)
    
    # Enable avatar on agent
    agent.avatar_enabled = True
    db.commit()
    
    return {
        "avatar_id": avatar.id,
        "status": "ready",
        "message": "Avatar uploaded successfully"
    }


@router.post("/{agent_id}/avatar/generate")
async def generate_avatar(
    agent_id: int,
    request: AvatarGenerationRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """AI-generate avatar for agent."""
    
    # Validate access
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    if not await check_ecosystem_access(current_user.id, agent.ecosystem_id, db):
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Check generation budget
    from modules.services.avatar_generation_service import check_generation_budget
    
    estimated_cost = 0.50  # Estimate based on provider
    if not await check_generation_budget(agent.ecosystem_id, estimated_cost, db):
        raise HTTPException(
            status_code=402,
            detail="Generation budget exceeded for this ecosystem"
        )
    
    # Create avatar record (processing status)
    avatar = AgentAvatar(
        agent_id=agent_id,
        ecosystem_id=agent.ecosystem_id,
        model_url="",  # Will be set after generation
        design_type='ai_generated',
        designed_by_agent=request.designed_by_agent,
        generation_provider=request.provider,
        generation_prompt=request.generation_prompt,
        generation_config=request.dict(),
        processing_status='processing',
        created_by_user_id=current_user.id
    )
    
    db.add(avatar)
    db.commit()
    db.refresh(avatar)
    
    # Trigger background generation
    from modules.services.avatar_generation_service import generate_avatar_background
    background_tasks.add_task(
        generate_avatar_background,
        avatar_id=avatar.id,
        db=db
    )
    
    return {
        "avatar_id": avatar.id,
        "generation_job_id": f"gen_{avatar.id}",
        "status": "processing",
        "estimated_completion_seconds": 120,
        "cost_estimate": estimated_cost
    }


@router.post("/{agent_id}/avatar/self-design")
async def agent_self_design(
    agent_id: int,
    request: AgentSelfDesignRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Agent designs its own avatar using AI."""
    
    # Validate access
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    if not await check_ecosystem_access(current_user.id, agent.ecosystem_id, db):
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Execute self-design workflow
    service = AvatarSelfDesignService()
    
    try:
        result = await service.execute_self_design(
            agent=agent,
            conversation_id=request.conversation_id,
            user_id=current_user.id,
            approval_required=request.approval_required
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Avatar self-design failed: {str(e)}"
        )


@router.put("/{agent_id}/avatar/{avatar_id}")
async def update_avatar_config(
    agent_id: int,
    avatar_id: int,
    request: AvatarConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update avatar configuration."""
    
    # Validate access
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    if not await check_ecosystem_access(current_user.id, agent.ecosystem_id, db):
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Get avatar
    avatar = db.query(AgentAvatar).filter(
        AgentAvatar.id == avatar_id,
        AgentAvatar.agent_id == agent_id
    ).first()
    
    if not avatar:
        raise HTTPException(status_code=404, detail="Avatar not found")
    
    # Update configuration
    avatar.avatar_config = request.avatar_config
    
    if request.is_active is not None:
        if request.is_active:
            # Deactivate other avatars
            db.query(AgentAvatar).filter(
                AgentAvatar.agent_id == agent_id,
                AgentAvatar.id != avatar_id
            ).update({"is_active": False})
        
        avatar.is_active = request.is_active
    
    db.commit()
    db.refresh(avatar)
    
    return {
        "avatar_id": avatar.id,
        "message": "Avatar updated successfully"
    }


async def check_ecosystem_access(
    user_id: int,
    ecosystem_id: int,
    db: Session
) -> bool:
    """Check if user has access to ecosystem."""
    from modules.models import UserEcosystemMembership
    
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user_id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()
    
    return membership is not None
```

---

## 📦 Database Migration

**File**: `alembic/versions/XXXXXX_add_live2d_avatar_support.py`

```python
"""Add Live2D avatar support

Revision ID: add_live2d_avatars
Revises: [previous_revision]
Create Date: 2025-10-30

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'add_live2d_avatars'
down_revision = '[previous_revision]'  # Update with actual previous revision
branch_labels = None
depends_on = None


def upgrade():
    # Add avatar columns to agents table
    op.add_column('agents',
        sa.Column('avatar_config', postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default='{}')
    )
    op.add_column('agents',
        sa.Column('avatar_enabled', sa.Boolean(), nullable=True, server_default='false')
    )
    
    # Create agent_avatars table
    op.create_table(
        'agent_avatars',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('agent_id', sa.Integer(), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('model_url', sa.Text(), nullable=False),
        sa.Column('model_version', sa.Text(), nullable=True, server_default='4.0.0'),
        sa.Column('generation_provider', sa.Text(), nullable=True),
        sa.Column('generation_prompt', sa.Text(), nullable=True),
        sa.Column('generation_config', postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default='{}'),
        sa.Column('generation_cost', sa.Numeric(10, 4), nullable=True),
        sa.Column('design_type', sa.Text(), nullable=False, server_default='custom'),
        sa.Column('designed_by_agent', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('design_iteration', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('parent_avatar_id', sa.Integer(), nullable=True),
        sa.Column('avatar_config', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('processing_status', sa.Text(), nullable=False, server_default='pending'),
        sa.Column('processing_error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_by_user_id', sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['parent_avatar_id'], ['agent_avatars.id']),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id']),
    )
    
    # Create indexes
    op.create_index('idx_agent_avatars_ecosystem', 'agent_avatars', ['ecosystem_id'])
    op.create_index('idx_agent_avatars_agent', 'agent_avatars', ['agent_id'])
    op.create_index('idx_agent_avatars_status', 'agent_avatars', ['processing_status'])
    
    # Create unique constraint for active avatar
    op.create_index(
        'idx_unique_active_avatar_per_agent',
        'agent_avatars',
        ['agent_id', 'is_active'],
        unique=True,
        postgresql_where=sa.text('is_active = true')
    )
    
    # Create ecosystem_avatar_library table
    op.create_table(
        'ecosystem_avatar_library',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('tags', postgresql.ARRAY(sa.Text()), nullable=True, server_default='{}'),
        sa.Column('model_url', sa.Text(), nullable=False),
        sa.Column('thumbnail_url', sa.Text(), nullable=True),
        sa.Column('model_version', sa.Text(), nullable=True, server_default='4.0.0'),
        sa.Column('avatar_config', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('is_public', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('usage_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_by_user_id', sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id']),
    )
    
    # Create indexes
    op.create_index('idx_avatar_library_ecosystem', 'ecosystem_avatar_library', ['ecosystem_id'])
    op.create_index(
        'idx_avatar_library_public',
        'ecosystem_avatar_library',
        ['is_public'],
        postgresql_where=sa.text('is_public = true')
    )
    
    # Create avatar_generation_costs table
    op.create_table(
        'avatar_generation_costs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('agent_id', sa.Integer(), nullable=True),
        sa.Column('provider', sa.String(50), nullable=False),
        sa.Column('operation', sa.String(50), nullable=False),
        sa.Column('cost_usd', sa.Numeric(10, 4), nullable=False),
        sa.Column('generation_params', postgresql.JSONB(astext_type=sa.Text()), nullable=True, server_default='{}'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='SET NULL'),
    )
    
    # Create indexes
    op.create_index('idx_avatar_costs_ecosystem', 'avatar_generation_costs', ['ecosystem_id'])
    op.create_index('idx_avatar_costs_created_at', 'avatar_generation_costs', ['created_at'])


def downgrade():
    # Drop tables in reverse order
    op.drop_table('avatar_generation_costs')
    op.drop_table('ecosystem_avatar_library')
    op.drop_table('agent_avatars')
    
    # Drop columns from agents table
    op.drop_column('agents', 'avatar_enabled')
    op.drop_column('agents', 'avatar_config')
```

---

## 🧪 Testing Examples

### Unit Test: Avatar Configuration Validation

```python
# tests/unit/test_avatar_config.py

import pytest
from modules.services.avatar_validation import validate_avatar_config

def test_valid_avatar_config():
    """Test valid avatar configuration."""
    config = {
        "model_url": "https://cdn.example.com/model.json",
        "expressions": {
            "neutral": "exp_neutral",
            "happy": "exp_smile"
        },
        "lip_sync": {
            "enabled": True,
            "viseme_mapping": {
                "A": "mouth_a"
            },
            "smoothing": 0.3
        }
    }
    
    result = validate_avatar_config(config)
    assert result is True

def test_invalid_lip_sync_smoothing():
    """Test invalid lip-sync smoothing value."""
    config = {
        "lip_sync": {
            "smoothing": 1.5  # Should be 0-1
        }
    }
    
    with pytest.raises(ValueError, match="smoothing must be between 0 and 1"):
        validate_avatar_config(config)
```

### Integration Test: Agent Self-Design

```python
# tests/integration/test_agent_self_design.py

import pytest
from modules.services.avatar_self_design_service import AvatarSelfDesignService
from modules.models import Agent, AgentAvatar

@pytest.mark.asyncio
async def test_agent_self_design_workflow(db_session, test_agent):
    """Test complete agent self-design workflow."""
    
    service = AvatarSelfDesignService()
    
    # Execute self-design
    result = await service.execute_self_design(
        agent=test_agent,
        conversation_id=None,
        user_id=1,
        approval_required=False
    )
    
    # Verify result
    assert result["status"] == "completed"
    assert "avatar_id" in result
    assert "design" in result
    
    # Verify avatar saved to database
    avatar = db_session.query(AgentAvatar).filter(
        AgentAvatar.id == result["avatar_id"]
    ).first()
    
    assert avatar is not None
    assert avatar.designed_by_agent is True
    assert avatar.generation_prompt is not None
    assert avatar.processing_status == "ready"
```

---

**Next Steps**:
1. Implement database migration
2. Set up PixiJS and Live2D libraries
3. Create `Live2DAvatarCanvas` component
4. Implement backend API routes
5. Add avatar tab to agent edit form
6. Test with sample Live2D models

