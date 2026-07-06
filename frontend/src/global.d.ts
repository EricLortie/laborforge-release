import '@mui/x-data-grid/themeAugmentation'
// src/global.d.ts

/// <reference types="vite/client" />

// React type declarations
declare module 'react' {
  export = React
  export as namespace React
}

declare module 'react/jsx-runtime' {
  export = React
  export as namespace React
}

// (your existing decls…)
declare module 'connect-history-api-fallback';

// MUI DataGrid theme augmentation lives here, as a type-only import

// Dev-only logging dedupe sets attached to window in MessageRenderer.
// Used to guarantee per-message log-once behavior in development.
declare global {
  interface Window {
    __loggedToolIcon?: Set<string | number>
    __loggedMessages?: Set<string | number>
  }
}
