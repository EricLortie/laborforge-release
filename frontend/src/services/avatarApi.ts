import { api } from '../api'
import type { FaceDefinition } from '../types/avatar'
import type { AgentAvatarPreferences, Live2DConfig } from '../types/live2d'
/**
 * Avatar API Service
 * 
 * Provides API calls for avatar management (wireframe, sprite, Live2D).
 */



export interface AvatarPosition {
  x: number;
  y: number;
  scale: number;
}

export type WireframeDetailLevel = 'low' | 'medium' | 'high';

export interface WireframeStyleConfig {
  /** Hex color like "#00ff00" */
  primaryColor?: string;
  /** Optional secondary (used for glow/halo) */
  glowColor?: string;
  /** Background color behind the wireframe */
  backgroundColor?: string;
  /** 0..1 glow strength (renderer-specific) */
  glowIntensity?: number;
  /** 0..1 vignette strength (renderer-specific) */
  vignette?: number;
  /** Optional per-component colors (keys like "head", "hair", "mouth") */
  componentColors?: Record<string, string>;
}

export interface WireframeConfig {
  /** Controls geometry complexity generated server-side */
  detail_level?: WireframeDetailLevel;
  /** Visual presentation controls (client-side) */
  style?: WireframeStyleConfig;
  /** Character-creator selections that constrain random generation */
  selections?: {
    eye_style?: 'auto' | 'simple' | 'varied' | 'complex';
    mouth_style?: 'auto' | 'simple' | 'varied' | 'complex';
    hair_style?: 'auto' | 'simple' | 'wavy' | 'complex';
    glasses_style?: 'auto' | 'round' | 'square' | 'aviator';
    facial_hair_style?: 'auto' | 'none' | 'mustache' | 'goatee' | 'beard';
    marking_kind?: 'auto' | 'none' | 'scar' | 'cheek_line' | 'beauty_mark';
  };
  /** Feature toggles controlling which components appear */
  features?: {
    hair?: boolean;
    ears?: boolean;
    glasses?: boolean;
    facial_hair?: boolean;
    markings?: boolean;
  };
}

export interface AvatarConfig {
  position?: AvatarPosition;
  idle_animation?: {
    enabled: boolean;
    blink_interval_ms?: number;
    breathing_speed?: number;
  };
  lip_sync?: {
    enabled: boolean;
    smoothing?: number;
  };
  expressions?: Record<string, string>;
  avatar_type?: 'sprite' | 'live2d' | 'wireframe' | 'visualizer';

  // Sprite avatar assets/config (existing usage)
  layers?: Record<string, string>;
  visemes?: Record<string, string>;
  metadata?: Record<string, any>;

  /** Wireframe-only: stored face geometry */
  face_definition?: FaceDefinition & { metadata?: Record<string, any> };

  /** Wireframe-only: generation + styling */
  wireframe?: WireframeConfig;

  /** Live2D-specific configuration */
  live2d?: Live2DConfig;

  /** Audio-visualizer avatar config (podcast/visualizer mode) */
  visualizer?: {
    presetId?: number | null;
    presetSlug?: string;
    visualizerType?: string;
    config?: Record<string, any>;
  };

  /** Agent avatar preferences for auto-matching (used by Live2D) */
  avatarPreferences?: AgentAvatarPreferences;
}

export interface Avatar {
  id: number;
  agent_id: number;
  ecosystem_id: number;
  model_url: string;
  thumbnail_url?: string | null;
  design_type?: string;
  designed_by_agent?: boolean;
  avatar_config: AvatarConfig;
  is_active?: boolean;
  processing_status: 'pending' | 'processing' | 'ready' | 'failed';
  created_at: string;
}

export interface CreateAvatarRequest {
  model_url: string;
  design_type: string;
  avatar_config?: Partial<AvatarConfig>;
}

/**
 * Resolve an avatar's display type from either payload shape.
 *
 * The avatars API stores the type in the top-level `design_type` column
 * (what CreateAvatarRequest sends), but several consumers were written
 * against a legacy shape with `avatar_config.avatar_type` — which the API
 * never returns, so mode gating (wireframe/visualizer/podcast buttons)
 * silently evaluated to false for every agent and PodcastChatLayout always
 * fell back to a wireframe canvas that then errored. Agent-row payloads
 * (agents.avatar_config.avatar_type) still use the legacy field, so check
 * both.
 */
export function resolveAvatarType(
  avatar:
    | { design_type?: string | null; avatar_config?: { avatar_type?: string | null } | null }
    | null
    | undefined
): string | undefined {
  return (
    (avatar?.avatar_config as { avatar_type?: string | null } | null | undefined)?.avatar_type ??
    avatar?.design_type ??
    undefined
  );
}

export interface UpdateAvatarRequest {
  avatar_config?: Partial<AvatarConfig>;
  is_active?: boolean;
}

/**
 * Get avatar configuration for an agent
 */
export async function getAgentAvatar(agentId: number, ecosystemId: number): Promise<Avatar | null> {
  try {
    const response = await api.get(`/api/avatars/agents/${agentId}/avatar`, {
      headers: {
        'X-Ecosystem-ID': ecosystemId.toString()
      }
    });
    return response.data;
  } catch (error: any) {
    if (error.response?.status === 404) {
      return null;
    }
    throw error;
  }
}

/**
 * Create avatar for an agent
 */
export async function createAvatar(
  agentId: number,
  ecosystemId: number,
  request: CreateAvatarRequest
): Promise<Avatar> {
  const response = await api.post(`/api/avatars/agents/${agentId}/avatar`, request, {
    headers: {
      'X-Ecosystem-ID': ecosystemId.toString()
    }
  });
  return response.data;
}

/**
 * Update an avatar record (by avatar id)
 */
export async function updateAvatar(
  avatarId: number,
  ecosystemId: number,
  request: UpdateAvatarRequest
): Promise<Avatar> {
  const response = await api.put(`/api/avatars/avatars/${avatarId}`, request, {
    headers: {
      'X-Ecosystem-ID': ecosystemId.toString()
    }
  });
  return response.data;
}

/**
 * Create or update avatar for an agent (legacy)
 */
export async function updateAgentAvatar(
  agentId: number, 
  ecosystemId: number, 
  config: Partial<AvatarConfig>
): Promise<Avatar> {
  // Legacy behavior: update the agent's active avatar by fetching it first.
  const current = await getAgentAvatar(agentId, ecosystemId);
  if (!current) {
    throw new Error('No active avatar found for agent');
  }
  return updateAvatar(current.id, ecosystemId, { avatar_config: config });
}

/**
 * Trigger agent self-design (AI-generated avatar)
 */
export async function triggerAgentSelfDesign(
  agentId: number, 
  ecosystemId: number
): Promise<{ status: string; message: string }> {
  const response = await api.post(`/api/avatars/agents/${agentId}/avatar/self-design`, {}, {
    headers: {
      'X-Ecosystem-ID': ecosystemId.toString()
    }
  });
  return response.data;
}

/**
 * Generate test TTS audio for avatar lip-sync testing
 */
export async function generateTestTTS(
  agentId: number, 
  ecosystemId: number,
  text?: string
): Promise<Blob> {
  const response = await api.post(
    `/api/avatars/agents/${agentId}/test-tts`,
    { text: text || 'Hello, this is a test of the avatar lip sync system.' },
    {
      headers: {
        'X-Ecosystem-ID': ecosystemId.toString()
      },
      responseType: 'blob',
    }
  );
  return response.data;
}

/**
 * Generate wireframe avatar model for an agent
 */
export async function generateAvatarModel(
  agentId: number, 
  ecosystemId: number
): Promise<Avatar> {
  return createAvatar(agentId, ecosystemId, {
    model_url: '',
    design_type: 'wireframe',
    avatar_config: {
      avatar_type: 'wireframe',
    },
  });
}

/**
 * List all avatars for an agent
 */
export async function listAgentAvatars(agentId: number, ecosystemId: number): Promise<Avatar[]> {
  const response = await api.get(`/api/avatars/agents/${agentId}/avatars`, {
    headers: {
      'X-Ecosystem-ID': ecosystemId.toString()
    }
  });
  return response.data;
}

/**
 * Delete an avatar
 */
export async function deleteAvatar(avatarId: number, ecosystemId: number): Promise<void> {
  await api.delete(`/api/avatars/avatars/${avatarId}`, {
    headers: {
      'X-Ecosystem-ID': ecosystemId.toString()
    }
  });
}

/**
 * Toggle avatar enabled/disabled for an agent
 */
export async function toggleAgentAvatar(
  agentId: number,
  ecosystemId: number,
  enabled: boolean
): Promise<{ agent_id: number; avatar_enabled: boolean; message: string }> {
  const response = await api.patch(`/api/avatars/agents/${agentId}/avatar/toggle?enabled=${enabled}`, {}, {
    headers: {
      'X-Ecosystem-ID': ecosystemId.toString()
    }
  });
  return response.data;
}
