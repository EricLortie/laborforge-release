import { describe, expect, it } from 'vitest'
import type { AudioReactivity, FaceParams, IdleAnimation, WireframeMetadata, WireframeStyleConfig } from '../../types/avatar'
import { audioFrameToParams, createDefaultFaceParams } from './AudioToParams'
import { EXPRESSION_PRESETS, blendExpressionIntoParams, lerpFaceParams } from './FaceRig'
/**
 * WireframeAvatarCanvas Tests
 *
 * Tests for wireframe avatar idle animations, audio reactivity, and style configuration.
 * These tests focus on the pure logic functions that can be tested without DOM/Three.js.
 */



/**
 * Audio reactivity multipliers (matching the component)
 */
const AUDIO_REACTIVITY_MULTIPLIERS: Record<AudioReactivity, number> = {
  none: 0,
  minimal: 0.3,
  standard: 1.0,
  intense: 1.8,
  chaotic: 2.5,
};

/**
 * Simulates idle animation calculation logic
 */
interface IdleAnimationState {
  type: IdleAnimation;
  time: number;
  breathPhase: number;
  pulsePhase: number;
  glitchTimer: number;
  glitchActive: boolean;
  glitchIntensity: number;
}

function calculateIdleAnimationEffects(
  state: IdleAnimationState,
  deltaTime: number
): { scale: number; opacity: number; glitchOffset: { x: number; y: number } } {
  let scale = 1.0;
  let opacity = 1.0;
  let glitchOffset = { x: 0, y: 0 };

  state.time += deltaTime;

  switch (state.type) {
    case 'breathing':
      state.breathPhase += deltaTime * 0.8;
      scale = 1.0 + Math.sin(state.breathPhase) * 0.008;
      break;

    case 'pulsing':
      state.pulsePhase += deltaTime * 2.5;
      opacity = 0.85 + Math.sin(state.pulsePhase) * 0.15;
      scale = 1.0 + Math.sin(state.pulsePhase * 0.5) * 0.003;
      break;

    case 'glitching':
      state.glitchTimer += deltaTime;
      // Deterministic glitch for testing (normally uses Math.random())
      if (!state.glitchActive && state.glitchTimer > 0.5) {
        state.glitchActive = true;
        state.glitchTimer = 0;
        state.glitchIntensity = 0.015;
      }
      if (state.glitchActive) {
        if (state.glitchTimer > 0.1) {
          state.glitchActive = false;
          state.glitchIntensity = 0;
        } else {
          glitchOffset.x = state.glitchIntensity;
          glitchOffset.y = -state.glitchIntensity;
        }
      }
      break;

    case 'subtle':
    default:
      state.breathPhase += deltaTime * 0.5;
      scale = 1.0 + Math.sin(state.breathPhase) * 0.003;
      break;

    case 'none':
      // No animation
      break;
  }

  return { scale, opacity, glitchOffset };
}

/**
 * Applies audio reactivity multiplier to face params
 */
function applyAudioReactivity(params: FaceParams, multiplier: number): FaceParams {
  return {
    jawOpen: params.jawOpen * multiplier,
    mouthWide: params.mouthWide * multiplier,
    smile: params.smile * multiplier,
    browUp: params.browUp * multiplier,
    browPinch: params.browPinch * multiplier,
    headNod: params.headNod * multiplier,
    headTilt: params.headTilt * multiplier,
  };
}

/**
 * Extracts style configuration from wireframe metadata
 */
function extractStyleConfig(
  metadata: WireframeMetadata | null,
  legacyStyle?: Record<string, unknown>
): {
  primaryColor: string;
  glowColor: string;
  glowIntensity: number;
  idleAnimation: IdleAnimation;
  audioReactivity: AudioReactivity;
} {
  const archetypeStyle = metadata?.style || {};

  return {
    primaryColor:
      archetypeStyle.suggested_primary_color ||
      (typeof legacyStyle?.primaryColor === 'string' ? legacyStyle.primaryColor : '#00ff00'),
    glowColor:
      archetypeStyle.suggested_glow_color ||
      (typeof legacyStyle?.glowColor === 'string' ? legacyStyle.glowColor : '#00ff88'),
    glowIntensity:
      archetypeStyle.suggested_glow_intensity ??
      (typeof legacyStyle?.glowIntensity === 'number' ? legacyStyle.glowIntensity : 0.35),
    idleAnimation: archetypeStyle.idle_animation || 'subtle',
    audioReactivity: archetypeStyle.audio_reactivity || 'standard',
  };
}

describe('WireframeAvatarCanvas idle animations', () => {
  describe('breathing animation', () => {
    it('should oscillate scale smoothly', () => {
      const state: IdleAnimationState = {
        type: 'breathing',
        time: 0,
        breathPhase: 0,
        pulsePhase: 0,
        glitchTimer: 0,
        glitchActive: false,
        glitchIntensity: 0,
      };

      // Simulate several frames
      const scales: number[] = [];
      for (let i = 0; i < 100; i++) {
        const effects = calculateIdleAnimationEffects(state, 0.016); // ~60fps
        scales.push(effects.scale);
      }

      // Scale should vary around 1.0
      const minScale = Math.min(...scales);
      const maxScale = Math.max(...scales);
      expect(minScale).toBeGreaterThan(0.99);
      expect(maxScale).toBeLessThan(1.01);
      expect(maxScale - minScale).toBeGreaterThan(0); // Some variation
    });

    it('should not affect opacity', () => {
      const state: IdleAnimationState = {
        type: 'breathing',
        time: 0,
        breathPhase: 0,
        pulsePhase: 0,
        glitchTimer: 0,
        glitchActive: false,
        glitchIntensity: 0,
      };

      for (let i = 0; i < 50; i++) {
        const effects = calculateIdleAnimationEffects(state, 0.016);
        expect(effects.opacity).toBe(1.0);
      }
    });
  });

  describe('pulsing animation', () => {
    it('should oscillate opacity', () => {
      const state: IdleAnimationState = {
        type: 'pulsing',
        time: 0,
        breathPhase: 0,
        pulsePhase: 0,
        glitchTimer: 0,
        glitchActive: false,
        glitchIntensity: 0,
      };

      const opacities: number[] = [];
      for (let i = 0; i < 100; i++) {
        const effects = calculateIdleAnimationEffects(state, 0.016);
        opacities.push(effects.opacity);
      }

      const minOpacity = Math.min(...opacities);
      const maxOpacity = Math.max(...opacities);
      expect(minOpacity).toBeGreaterThanOrEqual(0.7);
      expect(maxOpacity).toBeLessThanOrEqual(1.0);
      expect(maxOpacity - minOpacity).toBeGreaterThan(0.1);
    });

    it('should also affect scale slightly', () => {
      const state: IdleAnimationState = {
        type: 'pulsing',
        time: 0,
        breathPhase: 0,
        pulsePhase: 0,
        glitchTimer: 0,
        glitchActive: false,
        glitchIntensity: 0,
      };

      const scales: number[] = [];
      for (let i = 0; i < 100; i++) {
        const effects = calculateIdleAnimationEffects(state, 0.016);
        scales.push(effects.scale);
      }

      const minScale = Math.min(...scales);
      const maxScale = Math.max(...scales);
      expect(maxScale - minScale).toBeGreaterThan(0);
    });
  });

  describe('glitching animation', () => {
    it('should produce offset when glitch is active', () => {
      const state: IdleAnimationState = {
        type: 'glitching',
        time: 0,
        breathPhase: 0,
        pulsePhase: 0,
        glitchTimer: 0.6, // Past threshold
        glitchActive: false,
        glitchIntensity: 0,
      };

      // Trigger glitch
      let effects = calculateIdleAnimationEffects(state, 0.016);
      expect(state.glitchActive).toBe(true);

      // Check offset during glitch
      effects = calculateIdleAnimationEffects(state, 0.016);
      expect(effects.glitchOffset.x).not.toBe(0);
      expect(effects.glitchOffset.y).not.toBe(0);
    });

    it('should reset glitch after duration', () => {
      const state: IdleAnimationState = {
        type: 'glitching',
        time: 0,
        breathPhase: 0,
        pulsePhase: 0,
        glitchTimer: 0,
        glitchActive: true,
        glitchIntensity: 0.015,
      };

      // Run past glitch duration
      for (let i = 0; i < 10; i++) {
        calculateIdleAnimationEffects(state, 0.016);
      }

      expect(state.glitchActive).toBe(false);
      expect(state.glitchIntensity).toBe(0);
    });
  });

  describe('none animation', () => {
    it('should produce no effects', () => {
      const state: IdleAnimationState = {
        type: 'none',
        time: 0,
        breathPhase: 0,
        pulsePhase: 0,
        glitchTimer: 0,
        glitchActive: false,
        glitchIntensity: 0,
      };

      for (let i = 0; i < 50; i++) {
        const effects = calculateIdleAnimationEffects(state, 0.016);
        expect(effects.scale).toBe(1.0);
        expect(effects.opacity).toBe(1.0);
        expect(effects.glitchOffset.x).toBe(0);
        expect(effects.glitchOffset.y).toBe(0);
      }
    });
  });
});

describe('WireframeAvatarCanvas audio reactivity', () => {
  describe('AUDIO_REACTIVITY_MULTIPLIERS', () => {
    it('should have all expected levels', () => {
      expect(AUDIO_REACTIVITY_MULTIPLIERS.none).toBe(0);
      expect(AUDIO_REACTIVITY_MULTIPLIERS.minimal).toBe(0.3);
      expect(AUDIO_REACTIVITY_MULTIPLIERS.standard).toBe(1.0);
      expect(AUDIO_REACTIVITY_MULTIPLIERS.intense).toBe(1.8);
      expect(AUDIO_REACTIVITY_MULTIPLIERS.chaotic).toBe(2.5);
    });
  });

  describe('applyAudioReactivity', () => {
    it('should scale all params by multiplier', () => {
      const params: FaceParams = {
        jawOpen: 0.5,
        mouthWide: 0.3,
        smile: 0.2,
        browUp: 0.1,
        browPinch: 0.05,
        headNod: 0.02,
        headTilt: 0.01,
      };

      const scaled = applyAudioReactivity(params, 2.0);

      expect(scaled.jawOpen).toBe(1.0);
      expect(scaled.mouthWide).toBe(0.6);
      expect(scaled.smile).toBe(0.4);
      expect(scaled.browUp).toBe(0.2);
      expect(scaled.browPinch).toBe(0.1);
      expect(scaled.headNod).toBe(0.04);
      expect(scaled.headTilt).toBe(0.02);
    });

    it('should zero all params when multiplier is 0', () => {
      const params: FaceParams = {
        jawOpen: 0.5,
        mouthWide: 0.3,
        smile: 0.2,
        browUp: 0.1,
        browPinch: 0.05,
        headNod: 0.02,
        headTilt: 0.01,
      };

      const scaled = applyAudioReactivity(params, 0);

      expect(scaled.jawOpen).toBe(0);
      expect(scaled.mouthWide).toBe(0);
      expect(scaled.smile).toBe(0);
    });

    it('should preserve params when multiplier is 1', () => {
      const params: FaceParams = {
        jawOpen: 0.5,
        mouthWide: 0.3,
        smile: 0.2,
        browUp: 0.1,
        browPinch: 0.05,
        headNod: 0.02,
        headTilt: 0.01,
      };

      const scaled = applyAudioReactivity(params, 1.0);

      expect(scaled).toEqual(params);
    });
  });
});

describe('WireframeAvatarCanvas style configuration', () => {
  describe('extractStyleConfig', () => {
    it('should use archetype style hints when available', () => {
      const metadata: WireframeMetadata = {
        archetype: 'robotic',
        style: {
          suggested_primary_color: '#00ff88',
          suggested_glow_color: '#00ffcc',
          suggested_glow_intensity: 0.6,
          idle_animation: 'glitching',
          audio_reactivity: 'standard',
        },
      };

      const config = extractStyleConfig(metadata);

      expect(config.primaryColor).toBe('#00ff88');
      expect(config.glowColor).toBe('#00ffcc');
      expect(config.glowIntensity).toBe(0.6);
      expect(config.idleAnimation).toBe('glitching');
      expect(config.audioReactivity).toBe('standard');
    });

    it('should fall back to legacy style when no archetype hints', () => {
      const legacyStyle = {
        primaryColor: '#ff0000',
        glowColor: '#ff8888',
        glowIntensity: 0.5,
      };

      const config = extractStyleConfig(null, legacyStyle);

      expect(config.primaryColor).toBe('#ff0000');
      expect(config.glowColor).toBe('#ff8888');
      expect(config.glowIntensity).toBe(0.5);
    });

    it('should use defaults when no config available', () => {
      const config = extractStyleConfig(null);

      expect(config.primaryColor).toBe('#00ff00');
      expect(config.glowColor).toBe('#00ff88');
      expect(config.glowIntensity).toBe(0.35);
      expect(config.idleAnimation).toBe('subtle');
      expect(config.audioReactivity).toBe('standard');
    });

    it('should prioritize archetype style over legacy', () => {
      const metadata: WireframeMetadata = {
        archetype: 'ethereal',
        style: {
          suggested_primary_color: '#88ffff',
          suggested_glow_color: '#ffffff',
        },
      };
      const legacyStyle = {
        primaryColor: '#ff0000',
        glowColor: '#ff8888',
      };

      const config = extractStyleConfig(metadata, legacyStyle);

      expect(config.primaryColor).toBe('#88ffff');
      expect(config.glowColor).toBe('#ffffff');
    });
  });
});

describe('WireframeAvatarCanvas expression blending', () => {
  it('should blend audio params with expression preset', () => {
    const audioParams: FaceParams = {
      jawOpen: 0.3,
      mouthWide: 0.1,
      smile: 0,
      browUp: 0,
      browPinch: 0,
      headNod: 0,
      headTilt: 0,
    };

    const blended = blendExpressionIntoParams(audioParams, 'happy', 1.0);

    // Happy preset adds to smile
    expect(blended.smile).toBeGreaterThan(audioParams.smile);
    // Jaw open should still reflect audio
    expect(blended.jawOpen).toBe(0.3);
  });

  it('should respect intensity parameter', () => {
    const baseParams = createDefaultFaceParams();

    const halfIntensity = blendExpressionIntoParams(baseParams, 'surprised', 0.5);
    const fullIntensity = blendExpressionIntoParams(baseParams, 'surprised', 1.0);

    expect(fullIntensity.browUp).toBeGreaterThan(halfIntensity.browUp);
    expect(fullIntensity.jawOpen).toBeGreaterThan(halfIntensity.jawOpen);
  });
});

describe('WireframeAvatarCanvas param interpolation', () => {
  it('should interpolate between two param sets', () => {
    const from: FaceParams = {
      jawOpen: 0,
      mouthWide: 0,
      smile: 0,
      browUp: 0,
      browPinch: 0,
      headNod: 0,
      headTilt: 0,
    };
    const to: FaceParams = {
      jawOpen: 1,
      mouthWide: 1,
      smile: 1,
      browUp: 1,
      browPinch: 1,
      headNod: 1,
      headTilt: 1,
    };

    const mid = lerpFaceParams(from, to, 0.5);

    expect(mid.jawOpen).toBe(0.5);
    expect(mid.mouthWide).toBe(0.5);
    expect(mid.smile).toBe(0.5);
    expect(mid.browUp).toBe(0.5);
  });

  it('should return from params at t=0', () => {
    const from: FaceParams = {
      jawOpen: 0.2,
      mouthWide: 0.3,
      smile: 0.4,
      browUp: 0.5,
      browPinch: 0.1,
      headNod: 0.05,
      headTilt: 0.02,
    };
    const to: FaceParams = {
      jawOpen: 1,
      mouthWide: 1,
      smile: 1,
      browUp: 1,
      browPinch: 1,
      headNod: 1,
      headTilt: 1,
    };

    const result = lerpFaceParams(from, to, 0);

    expect(result).toEqual(from);
  });

  it('should return to params at t=1', () => {
    const from: FaceParams = {
      jawOpen: 0,
      mouthWide: 0,
      smile: 0,
      browUp: 0,
      browPinch: 0,
      headNod: 0,
      headTilt: 0,
    };
    const to: FaceParams = {
      jawOpen: 0.8,
      mouthWide: 0.6,
      smile: 0.4,
      browUp: 0.3,
      browPinch: 0.2,
      headNod: 0.1,
      headTilt: 0.05,
    };

    const result = lerpFaceParams(from, to, 1);

    expect(result).toEqual(to);
  });
});
