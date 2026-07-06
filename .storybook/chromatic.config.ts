import { defineConfig } from 'chromatic';

export default defineConfig({
  // Chromatic project token - should be set as CHROMATIC_PROJECT_TOKEN env var
  projectToken: process.env.CHROMATIC_PROJECT_TOKEN,

  // Configuration for visual regression testing
  externals: [
    // External dependencies that should not be included in the bundle
    '**/node_modules/**',
  ],

  // Skip certain stories from Chromatic
  skip: [
    // Skip stories that don't need visual regression testing
    '**/stories/**',
  ],

  // Configuration for different viewports
  viewports: [
    320,  // Mobile
    768,  // Tablet
    1024, // Desktop
    1440, // Large desktop
  ],

  // Delay before taking screenshots to allow components to fully render
  delay: 1000,

  // Configuration for diff thresholds
  diffThreshold: 0.1, // 0.1% threshold for visual differences

  // Configuration for pause behavior
  pauseAnimationAtEnd: true,

  // Exit zero on changes (useful for CI)
  exitZeroOnChanges: false,

  // Auto-accept changes for certain branches
  autoAcceptChanges: process.env.BRANCH_NAME?.includes('main') ? false : true,

  // Build script configuration
  buildScriptName: 'build-storybook',

  // Output directory for built Storybook
  outputDir: 'storybook-static',

  // Configuration for different modes
  modes: {
    // Full regression testing mode
    'full-regression': {
      diffThreshold: 0.05, // Stricter threshold for full regression
      viewports: [320, 768, 1024, 1440, 1920],
    },

    // Quick mode for faster CI runs
    'quick': {
      diffThreshold: 0.2, // More lenient threshold for quick checks
      viewports: [1024], // Only test desktop viewport
      delay: 500, // Shorter delay
    },
  },

  // Story filters - only run chromatic on certain stories
  storyFilters: {
    // Include all stories by default
    include: ['**/*'],

    // Exclude certain patterns
    exclude: [
      '**/*.test.*', // Exclude test files
      '**/*.spec.*', // Exclude spec files
    ],
  },
});

