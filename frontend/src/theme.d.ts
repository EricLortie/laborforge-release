import '@mui/material/styles'
// Type declarations for extending Material-UI theme with category colors



declare module '@mui/material/styles' {
  interface Palette {
    category: {
      interaction: PaletteColor;
      content: PaletteColor;
      workflow: PaletteColor;
      infrastructure: PaletteColor;
      actions: PaletteColor;
      processing: PaletteColor;
      aiServices: PaletteColor;
      configuration: PaletteColor;
    };
  }

  interface PaletteOptions {
    category?: {
      interaction?: PaletteColorOptions;
      content?: PaletteColorOptions;
      workflow?: PaletteColorOptions;
      infrastructure?: PaletteColorOptions;
      actions?: PaletteColorOptions;
      processing?: PaletteColorOptions;
      aiServices?: PaletteColorOptions;
      configuration?: PaletteColorOptions;
    };
  }
}

