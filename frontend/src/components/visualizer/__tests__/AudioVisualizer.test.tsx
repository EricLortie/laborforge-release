import { render, screen } from '@testing-library/react'
import {
  beforeEach,
  describe,
  expect,
  it,
  vi
} from 'vitest'
import { COLOR_SCHEMES, REACTIVITY_MULTIPLIERS, createDefaultVisualizerConfig } from '../../../types/audioVisualizer'
import type { VisualizerConfig, VisualizerType } from '../../../types/audioVisualizer'
import { AudioVisualizer, isValidVisualizerType, useVisualizerTypes } from '../AudioVisualizer'
import { BarsVisualizer } from '../BarsVisualizer'
import { OrbVisualizer } from '../OrbVisualizer'
import { RadialVisualizer } from '../RadialVisualizer'
import { WaveformVisualizer } from '../WaveformVisualizer'
/**
 * Tests for AudioVisualizer Components
 *
 * Tests component rendering and configuration handling.
 */



// Mock canvas context
const mockCanvas = {
  getContext: vi.fn(() => ({
    fillStyle: '',
    strokeStyle: '',
    lineWidth: 1,
    globalAlpha: 1,
    lineCap: 'butt',
    lineJoin: 'miter',
    filter: '',
    save: vi.fn(),
    restore: vi.fn(),
    beginPath: vi.fn(),
    moveTo: vi.fn(),
    lineTo: vi.fn(),
    arc: vi.fn(),
    arcTo: vi.fn(),
    stroke: vi.fn(),
    fill: vi.fn(),
    fillRect: vi.fn(),
    clearRect: vi.fn(),
    scale: vi.fn(),
    setLineDash: vi.fn(),
    closePath: vi.fn(),
    rect: vi.fn(),
    quadraticCurveTo: vi.fn(),
    createLinearGradient: vi.fn(() => ({
      addColorStop: vi.fn(),
    })),
    createRadialGradient: vi.fn(() => ({
      addColorStop: vi.fn(),
    })),
  })),
};

// Mock HTMLCanvasElement
beforeEach(() => {
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(mockCanvas.getContext);
});

describe('AudioVisualizer', () => {
  const defaultConfig = createDefaultVisualizerConfig('bars', 'neon_green');

  it('renders without crashing', () => {
    render(<AudioVisualizer config={defaultConfig} />);
    // Canvas should be rendered
    const canvas = document.querySelector('canvas');
    expect(canvas).toBeDefined();
  });

  it('respects enabled flag', () => {
    const disabledConfig: VisualizerConfig = {
      ...defaultConfig,
      enabled: false,
    };
    const { container } = render(<AudioVisualizer config={disabledConfig} />);
    // Should not render anything when disabled
    expect(container.firstChild).toBeNull();
  });

  it('passes width and height to canvas', () => {
    render(<AudioVisualizer config={defaultConfig} width={500} height={300} />);
    const canvas = document.querySelector('canvas');
    expect(canvas?.style.width).toBe('500px');
    expect(canvas?.style.height).toBe('300px');
  });
});

describe('createDefaultVisualizerConfig', () => {
  it('creates config with correct type', () => {
    const barsConfig = createDefaultVisualizerConfig('bars', 'neon_green');
    expect(barsConfig.type).toBe('bars');

    const waveformConfig = createDefaultVisualizerConfig('waveform', 'cyberpunk');
    expect(waveformConfig.type).toBe('waveform');
  });

  it('applies color scheme', () => {
    const config = createDefaultVisualizerConfig('bars', 'cyberpunk');
    expect(config.colors.scheme).toBe('cyberpunk');
    expect(config.colors.primary).toBe(COLOR_SCHEMES.cyberpunk.primary);
  });

  it('includes type-specific config', () => {
    const barsConfig = createDefaultVisualizerConfig('bars', 'neon_green');
    expect(barsConfig.bars).toBeDefined();
    expect(barsConfig.bars?.bar_count).toBe(32);

    const waveformConfig = createDefaultVisualizerConfig('waveform', 'neon_green');
    expect(waveformConfig.waveform).toBeDefined();
    expect(waveformConfig.waveform?.samples).toBe(128);
  });
});

describe('isValidVisualizerType', () => {
  it('returns true for valid types', () => {
    expect(isValidVisualizerType('bars')).toBe(true);
    expect(isValidVisualizerType('waveform')).toBe(true);
    expect(isValidVisualizerType('radial')).toBe(true);
    expect(isValidVisualizerType('orb')).toBe(true);
    expect(isValidVisualizerType('neural')).toBe(true);
    expect(isValidVisualizerType('particles')).toBe(true);
    expect(isValidVisualizerType('spectrum')).toBe(true);
    expect(isValidVisualizerType('blocks')).toBe(true);
  });

  it('returns false for invalid types', () => {
    expect(isValidVisualizerType('invalid')).toBe(false);
    expect(isValidVisualizerType('')).toBe(false);
    expect(isValidVisualizerType('BARS')).toBe(false); // Case sensitive
  });
});

describe('COLOR_SCHEMES', () => {
  it('contains all expected schemes', () => {
    expect(COLOR_SCHEMES.neon_green).toBeDefined();
    expect(COLOR_SCHEMES.cyberpunk).toBeDefined();
    expect(COLOR_SCHEMES.sunset).toBeDefined();
    expect(COLOR_SCHEMES.ocean).toBeDefined();
    expect(COLOR_SCHEMES.monochrome).toBeDefined();
    expect(COLOR_SCHEMES.rainbow).toBeDefined();
    expect(COLOR_SCHEMES.fire).toBeDefined();
    expect(COLOR_SCHEMES.ice).toBeDefined();
    expect(COLOR_SCHEMES.custom).toBeDefined();
  });

  it('each scheme has valid hex colors', () => {
    const hexRegex = /^#[0-9a-fA-F]{6}$/;

    Object.values(COLOR_SCHEMES).forEach((scheme) => {
      expect(scheme.primary).toMatch(hexRegex);
      expect(scheme.secondary).toMatch(hexRegex);
      expect(scheme.accent).toMatch(hexRegex);
      expect(scheme.background).toMatch(hexRegex);
      expect(scheme.glow_color).toMatch(hexRegex);
    });
  });

  it('each scheme has valid glow intensity', () => {
    Object.values(COLOR_SCHEMES).forEach((scheme) => {
      expect(scheme.glow_intensity).toBeGreaterThanOrEqual(0);
      expect(scheme.glow_intensity).toBeLessThanOrEqual(1);
    });
  });
});

describe('REACTIVITY_MULTIPLIERS', () => {
  it('contains all levels', () => {
    expect(REACTIVITY_MULTIPLIERS.subtle).toBeDefined();
    expect(REACTIVITY_MULTIPLIERS.normal).toBeDefined();
    expect(REACTIVITY_MULTIPLIERS.intense).toBeDefined();
    expect(REACTIVITY_MULTIPLIERS.chaotic).toBeDefined();
  });

  it('multipliers increase with intensity', () => {
    expect(REACTIVITY_MULTIPLIERS.subtle).toBeLessThan(REACTIVITY_MULTIPLIERS.normal);
    expect(REACTIVITY_MULTIPLIERS.normal).toBeLessThan(REACTIVITY_MULTIPLIERS.intense);
    expect(REACTIVITY_MULTIPLIERS.intense).toBeLessThan(REACTIVITY_MULTIPLIERS.chaotic);
  });

  it('normal is 1.0', () => {
    expect(REACTIVITY_MULTIPLIERS.normal).toBe(1.0);
  });
});

describe('Individual Visualizers', () => {
  const defaultConfig = createDefaultVisualizerConfig('bars', 'neon_green');

  describe('BarsVisualizer', () => {
    it('renders without crashing', () => {
      render(<BarsVisualizer config={defaultConfig} audioData={null} />);
      expect(document.querySelector('canvas')).toBeDefined();
    });
  });

  describe('WaveformVisualizer', () => {
    it('renders without crashing', () => {
      const waveformConfig = createDefaultVisualizerConfig('waveform', 'neon_green');
      render(<WaveformVisualizer config={waveformConfig} audioData={null} />);
      expect(document.querySelector('canvas')).toBeDefined();
    });
  });

  describe('RadialVisualizer', () => {
    it('renders without crashing', () => {
      const radialConfig = createDefaultVisualizerConfig('radial', 'neon_green');
      render(<RadialVisualizer config={radialConfig} audioData={null} />);
      expect(document.querySelector('canvas')).toBeDefined();
    });
  });

  describe('OrbVisualizer', () => {
    it('renders without crashing', () => {
      const orbConfig = createDefaultVisualizerConfig('orb', 'neon_green');
      render(<OrbVisualizer config={orbConfig} audioData={null} />);
      expect(document.querySelector('canvas')).toBeDefined();
    });
  });
});
