
/**
 * Avatar Components
 *
 * Single entry point for every agent visual on every surface:
 * - AgentAvatar: identity-tier + activity-tier dispatcher (NEW — use this)
 *
 * Family-specific canvases (consumed by AgentAvatar at the activity tier):
 * - SpriteAvatarCanvas: simple sprite-based avatars
 * - WireframeAvatarCanvas: 3D wireframe face with audio-driven expressions
 * - Live2DAvatarCanvas: Live2D / Cubism models with lip-sync and expressions
 *
 * Avoid importing the family canvases directly outside of the dispatcher —
 * surfaces that need an avatar should `<AgentAvatar agent={…} size={…} />`.
 */

export { AgentAvatar, default as default } from './AgentAvatar';
export type { AgentAvatarProps, AgentAvatarSubject, AgentAvatarConfig } from './AgentAvatar';

export { default as SpriteAvatarCanvas } from './SpriteAvatarCanvas';
export { default as AvatarChatLayout } from './AvatarChatLayout';
export { default as WireframeAvatarCanvas } from './WireframeAvatarCanvas';
export { default as Live2DAvatarCanvas } from './Live2DAvatarCanvas';

// Re-export types
export type { Live2DAvatarCanvasProps } from './Live2DAvatarCanvas';

