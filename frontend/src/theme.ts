import { createTheme, type PaletteMode, type Theme } from '@mui/material'
import { blueGrey, deepPurple, grey, red } from '@mui/material/colors'
import { lighten } from '@mui/material/styles'
// src/theme.ts


export type BrandPalette = {
  primary?: string | null
  secondary?: string | null
}

function _normalizeHexColor(val: unknown): string | null {
  if (typeof val !== 'string') return null
  const s = val.trim()
  // Support #RGB and #RRGGBB
  const m = s.match(/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/)
  if (!m) return null
  if (m[1].length === 3) {
    const r = m[1][0]
    const g = m[1][1]
    const b = m[1][2]
    return `#${r}${r}${g}${g}${b}${b}`.toLowerCase()
  }
  return s.toLowerCase()
}

export function getTheme(mode: PaletteMode, brandPalette?: BrandPalette | null): Theme {
  const primaryHex = _normalizeHexColor(brandPalette?.primary)
  const secondaryHex = _normalizeHexColor(brandPalette?.secondary)

  // In dark mode, bias brand colors slightly lighter so they remain legible on dark surfaces.
  const primaryMain = primaryHex ? (mode === 'dark' ? lighten(primaryHex, 0.15) : primaryHex) : undefined
  const secondaryMain = secondaryHex ? (mode === 'dark' ? lighten(secondaryHex, 0.15) : secondaryHex) : undefined

  // 1) Build a base theme
  const base = createTheme({
    palette: {
      mode,
      primary: {
        main:         primaryMain || (mode === 'light' ? blueGrey[700] : blueGrey[600]),
        contrastText: '#fff',
      },
      secondary: {
        main:         secondaryMain || (mode === 'light' ? deepPurple[500] : deepPurple[200]),
        contrastText: '#fff',
      },
      error: { main: red.A400 },
      background: {
        default: mode === 'light' ? '#fafafa'  : '#121212',
        paper:   mode === 'light' ? '#ffffff'  : '#1e1e1e',
      },
      text: {
        primary:   mode === 'light' ? '#111'   : '#eee',
        secondary: mode === 'light' ? '#555'   : '#bbb',
      },
    },
    shape: { borderRadius: 8 },
    spacing: 8,
    typography: {
      fontFamily: ['Inter','Roboto','Helvetica','Arial','sans-serif'].join(','),
      h1: { fontSize: '2.5rem', fontWeight: 700 },
      h2: { fontSize: '2rem',   fontWeight: 600 },
      body1: { fontSize: '1rem' },
      button: { textTransform: 'none', fontWeight: 600 },
    },
    breakpoints: { values: { xs:0, sm:600, md:900, lg:1200, xl:1536 } },
    zIndex: {
      mobileStepper: 1000,
      appBar:        1100,
      drawer:       1200,
      modal:        1300,
      snackbar:     1400,
      tooltip:      1500
    },
    transitions: {
      duration: {
        shortest:       150,
        shorter:        200,
        short:          250,
        standard:       300,
        complex:        375,
        enteringScreen: 225,
        leavingScreen:  195
      }
    }
  })

  // Default contained button background per mode (to fix light grey bg with white text)
  // Choose a darker contained background in dark mode to keep light text legible
  const defaultContainedBg = base.palette.mode === 'light'
    ? base.palette.grey[300]
    : base.palette.grey[900]
  const defaultContainedHoverBg = base.palette.mode === 'light'
    ? base.palette.grey[200]
    : base.palette.grey[800]

  // 2) Layer component overrides using the base palette for safe contrast
  return createTheme(base, {
    palette: {
      mode,
      primary:   { ...base.palette.primary,   contrastText: base.palette.getContrastText(base.palette.primary.main) },
      secondary: { ...base.palette.secondary, contrastText: base.palette.getContrastText(base.palette.secondary.main) },
      // Functional Category Colors (for consistent semantic color coding across UI)
      category: {
        interaction: {
          main: mode === 'light' ? '#2196F3' : '#64B5F6',
          light: '#64B5F6',
          dark: '#1976D2'
        },
        content: {
          main: mode === 'light' ? '#4CAF50' : '#81C784',
          light: '#81C784',
          dark: '#388E3C'
        },
        workflow: {
          main: mode === 'light' ? '#9C27B0' : '#BA68C8',
          light: '#BA68C8',
          dark: '#7B1FA2'
        },
        infrastructure: {
          main: mode === 'light' ? '#FF9800' : '#FFB74D',
          light: '#FFB74D',
          dark: '#F57C00'
        },
        actions: {
          main: mode === 'light' ? '#F44336' : '#E57373',
          light: '#E57373',
          dark: '#D32F2F'
        },
        processing: {
          main: mode === 'light' ? '#00BCD4' : '#4DD0E1',
          light: '#4DD0E1',
          dark: '#0097A7'
        },
        aiServices: {
          main: mode === 'light' ? '#E91E63' : '#F06292',
          light: '#F06292',
          dark: '#C2185B'
        },
        configuration: {
          main: mode === 'light' ? '#607D8B' : '#90A4AE',
          light: '#90A4AE',
          dark: '#455A64'
        }
      }
    },
    components: {
      // Global baseline
      MuiCssBaseline: {
        styleOverrides: {
          // CSS custom properties for BlockMenu and safe-area support
          ':root': {
            // Safe-area insets for mobile (iOS notch, Android gesture bar)
            '--safe-area-inset-top': 'env(safe-area-inset-top, 0px)',
            '--safe-area-inset-right': 'env(safe-area-inset-right, 0px)',
            '--safe-area-inset-bottom': 'env(safe-area-inset-bottom, 0px)',
            '--safe-area-inset-left': 'env(safe-area-inset-left, 0px)',
            
            // Functional Category Colors (Semantic Color Schema)
            '--color-interaction': '#2196F3',         // Blue - Agents, chat, people, conversations
            '--color-content': '#4CAF50',             // Green - Documents, data, storage, knowledge
            '--color-workflow': '#9C27B0',            // Purple - Workflows, automation, triggers
            '--color-infrastructure': '#FF9800',      // Orange - System, monitoring, logs, health
            '--color-actions': '#F44336',             // Red - Actions, outputs, I/O operations
            '--color-processing': '#00BCD4',          // Cyan - Transformations, logic, control flow
            '--color-ai-services': '#E91E63',         // Pink - AI/ML operations, advanced capabilities
            '--color-configuration': '#607D8B',       // Blue Grey - Settings, admin, configuration
            
            // Dark Mode Variants (lighter shades for better contrast)
            '--color-interaction-dark': '#64B5F6',
            '--color-content-dark': '#81C784',
            '--color-workflow-dark': '#BA68C8',
            '--color-infrastructure-dark': '#FFB74D',
            '--color-actions-dark': '#E57373',
            '--color-processing-dark': '#4DD0E1',
            '--color-ai-services-dark': '#F06292',
            '--color-configuration-dark': '#90A4AE',
            
            // Surface tokens (for elevated surfaces in dark mode)
            '--surface-elevated': base.palette.mode === 'dark' ? base.palette.grey[800] : base.palette.background.paper,
            '--surface-elevated-hover': base.palette.mode === 'dark' ? base.palette.grey[700] : base.palette.action.hover,
            
            // Focus ring (for keyboard/VR navigation)
            '--focus-ring-width': '3px',
            '--focus-ring-color': base.palette.mode === 'dark' ? base.palette.primary.light : base.palette.primary.main,
            '--focus-ring-offset': '3px',
          },
          body: {
            backgroundColor: base.palette.background.default,
            color:           base.palette.text.primary,
          },
          // Global HTML element styling for dark theme
          pre: {
            backgroundColor: base.palette.mode === 'dark' ? grey[900] : grey[100],
            color: base.palette.text.primary,
            padding: base.spacing(1.5),
            borderRadius: base.shape.borderRadius,
            overflow: 'auto',
            border: `1px solid ${base.palette.divider}`,
            margin: `${base.spacing(1)} 0`,
            fontFamily: 'monospace',
            whiteSpace: 'pre-wrap'
          },
          code: {
            backgroundColor: base.palette.mode === 'dark' ? 'rgba(255, 255, 255, 0.1)' : 'rgba(0, 0, 0, 0.05)',
            color: base.palette.text.primary,
            padding: '2px 6px',
            borderRadius: base.shape.borderRadius / 2,
            fontFamily: 'monospace',
            fontSize: '0.875em'
          },
          'pre code': {
            backgroundColor: 'transparent',
            padding: 0,
            border: 'none'
          },
          blockquote: {
            borderLeft: `4px solid ${base.palette.primary.main}`,
            backgroundColor: base.palette.mode === 'dark' ? 'rgba(255, 255, 255, 0.05)' : 'rgba(0, 0, 0, 0.03)',
            paddingLeft: base.spacing(2),
            paddingTop: base.spacing(1),
            paddingBottom: base.spacing(1),
            marginTop: base.spacing(1),
            marginBottom: base.spacing(1),
            fontStyle: 'italic',
            color: base.palette.text.secondary
          },
          'a': {
            color: base.palette.mode === 'dark' ? base.palette.primary.light : base.palette.primary.main,
            textDecoration: 'underline',
            '&:hover': {
              color: base.palette.primary.main
            }
          }
        }
      },

      // Surfaces — use theme callback so palette is resolved at render time (avoids white tables in dark mode)
      MuiPaper: {
        defaultProps: { elevation: 1 },
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({
            backgroundColor: theme.palette.background.paper,
            color: theme.palette.text.primary,
          }),
        },
      },
      MuiCard: {
        defaultProps: { elevation: 2 },
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({
            backgroundColor: theme.palette.background.paper,
            color: theme.palette.text.primary,
          }),
        },
      },
      MuiCardHeader: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({ padding: theme.spacing(2) }),
          title: { fontWeight: 600 },
        },
      },
      MuiCardContent: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({ padding: theme.spacing(2), color: theme.palette.text.primary }),
        },
      },
      MuiCardActions: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({ padding: theme.spacing(1), color: theme.palette.text.primary }),
        },
      },

      // App bar
      MuiAppBar: {
        styleOverrides: {
          colorPrimary: {
            backgroundColor: base.palette.primary.main,
            color:           base.palette.primary.contrastText
          }
        }
      },

      // Buttons - Using proper MUI styleOverrides keys for maximum specificity
      MuiButton: {
        defaultProps: { disableElevation: true },
        styleOverrides: {
          root: {
            borderRadius: base.shape.borderRadius,
            padding:      `${base.spacing(1)} ${base.spacing(2)}`,
          },
          // ============ CONTAINED VARIANTS ============
          contained: {
            // Fix default contained buttons (no color specified)
            backgroundColor: defaultContainedBg,
            color: base.palette.text.primary,
            '&:hover': { backgroundColor: defaultContainedHoverBg }
          },
          containedPrimary: {
            backgroundColor: base.palette.mode === 'dark' ? base.palette.primary.dark : base.palette.primary.main,
            color: base.palette.primary.contrastText,
          },
          containedSecondary: {
            color: base.palette.secondary.contrastText,
            backgroundColor: base.palette.secondary.main,
          },
          containedError: {
            color: base.palette.common.white,
            backgroundColor: base.palette.error.main,
          },
          containedInherit: {
            backgroundColor: defaultContainedBg,
            '&:hover': { backgroundColor: defaultContainedHoverBg },
          },
          // ============ OUTLINED VARIANTS ============
          // Default outlined (no color) - bright in dark mode
          outlined: {
            color: base.palette.mode === 'dark' ? '#90caf9' : base.palette.text.primary,
            borderColor: base.palette.mode === 'dark' ? '#90caf9' : base.palette.grey[400],
            '&:hover': {
              backgroundColor: base.palette.mode === 'dark' ? 'rgba(144, 202, 249, 0.12)' : base.palette.action.hover,
              borderColor: base.palette.mode === 'dark' ? '#90caf9' : base.palette.grey[600],
            },
          },
          // Outlined Primary - EXPLICIT bright blue in dark mode
          outlinedPrimary: {
            color: base.palette.mode === 'dark' ? '#90caf9' : base.palette.primary.main,
            borderColor: base.palette.mode === 'dark' ? '#90caf9' : base.palette.primary.main,
            '&:hover': {
              backgroundColor: base.palette.mode === 'dark' ? 'rgba(144, 202, 249, 0.15)' : 'rgba(25, 118, 210, 0.08)',
              borderColor: base.palette.mode === 'dark' ? '#90caf9' : base.palette.primary.main,
            },
          },
          outlinedSecondary: {
            color: base.palette.mode === 'dark' ? '#ce93d8' : base.palette.secondary.main,
            borderColor: base.palette.mode === 'dark' ? '#ce93d8' : base.palette.secondary.main,
            '&:hover': {
              backgroundColor: base.palette.mode === 'dark' ? 'rgba(206, 147, 216, 0.15)' : 'rgba(156, 39, 176, 0.08)',
              borderColor: base.palette.mode === 'dark' ? '#ce93d8' : base.palette.secondary.main,
            },
          },
          outlinedError: {
            color: base.palette.mode === 'dark' ? '#f48fb1' : base.palette.error.main,
            borderColor: base.palette.mode === 'dark' ? '#f48fb1' : base.palette.error.main,
            '&:hover': {
              backgroundColor: base.palette.mode === 'dark' ? 'rgba(244, 143, 177, 0.15)' : 'rgba(244, 67, 54, 0.08)',
              borderColor: base.palette.mode === 'dark' ? '#f48fb1' : base.palette.error.main,
            },
          },
          outlinedInherit: {
            color: base.palette.mode === 'dark' ? '#90caf9' : 'inherit',
            borderColor: base.palette.mode === 'dark' ? '#90caf9' : base.palette.grey[400],
            '&:hover': {
              backgroundColor: base.palette.mode === 'dark' ? 'rgba(144, 202, 249, 0.12)' : base.palette.action.hover,
            },
          },
          // ============ TEXT VARIANTS ============
          text: {
            color: base.palette.mode === 'dark' ? '#90caf9' : base.palette.text.primary,
            '&:hover': {
              backgroundColor: base.palette.mode === 'dark' ? 'rgba(144, 202, 249, 0.08)' : base.palette.action.hover,
            },
          },
          textPrimary: { 
            color: base.palette.mode === 'dark' ? '#90caf9' : base.palette.primary.main,
            fontWeight: base.palette.mode === 'dark' ? 600 : 400,
          },
          textSecondary: { 
            color: base.palette.mode === 'dark' ? '#ce93d8' : base.palette.secondary.main,
            fontWeight: base.palette.mode === 'dark' ? 600 : 400,
          },
          textError: { 
            color: base.palette.mode === 'dark' ? '#f48fb1' : base.palette.error.main,
            fontWeight: base.palette.mode === 'dark' ? 600 : 400,
          },
          textInherit: {
            color: base.palette.mode === 'dark' ? '#90caf9' : 'inherit',
          },
        }
      },
      MuiIconButton: { 
        styleOverrides: { 
          root: { 
            // Default icon buttons use bright blue in dark mode for visibility
            color: base.palette.mode === 'dark' ? '#90caf9' : base.palette.text.primary,
            '&:hover': {
              backgroundColor: base.palette.mode === 'dark' ? 'rgba(144, 202, 249, 0.08)' : base.palette.action.hover,
            }
          } 
        } 
      },

      // Chips (e.g., tags, labels) - Bright colors in dark mode
      MuiChip: {
        styleOverrides: {
          // Default chip (no variant/color) - bright in dark mode
          root: {
            color: base.palette.mode === 'dark' ? '#e0e0e0' : base.palette.text.primary,
          },
          // Outlined chips - bright border and text in dark mode
          outlined: {
            color: base.palette.mode === 'dark' ? '#90caf9' : base.palette.text.primary,
            borderColor: base.palette.mode === 'dark' ? '#90caf9' : base.palette.grey[400],
          },
          // Filled chips - visible background in dark mode
          filled: {
            backgroundColor: base.palette.mode === 'dark' ? base.palette.grey[700] : base.palette.grey[200],
            color: base.palette.mode === 'dark' ? '#fff' : base.palette.text.primary,
          },
          outlinedPrimary: {
            color: base.palette.mode === 'dark' ? '#90caf9' : base.palette.primary.main,
            borderColor: base.palette.mode === 'dark' ? '#90caf9' : base.palette.primary.main,
          },
          outlinedSecondary: {
            color: base.palette.mode === 'dark' ? '#ce93d8' : base.palette.secondary.main,
            borderColor: base.palette.mode === 'dark' ? '#ce93d8' : base.palette.secondary.main,
          },
          filledPrimary: {
            color: base.palette.getContrastText(base.palette.primary.main),
          },
          // Clickable chips need visible hover
          clickable: {
            '&:hover': {
              backgroundColor: base.palette.mode === 'dark' ? 'rgba(144, 202, 249, 0.15)' : base.palette.action.hover,
            },
          },
          // Delete icon
          deleteIcon: {
            color: base.palette.mode === 'dark' ? '#90caf9' : base.palette.text.secondary,
            '&:hover': {
              color: base.palette.mode === 'dark' ? '#f48fb1' : base.palette.error.main,
            },
          },
        },
      },

      // Links
      MuiLink: {
        styleOverrides: {
          root: {
            color: base.palette.mode === 'dark' 
              ? base.palette.primary.light 
              : base.palette.primary.main,
            textDecoration: 'none',
            fontWeight: base.palette.mode === 'dark' ? 500 : 400,
            '&:hover': { 
              textDecoration: 'underline',
              color: base.palette.mode === 'dark'
                ? '#fff'
                : base.palette.primary.dark
            },
            // When Link is used as a button on dark backgrounds
            '&[component="button"]': {
              color: base.palette.mode === 'dark' ? '#fff' : base.palette.primary.main,
              fontWeight: base.palette.mode === 'dark' ? 600 : 500,
            }
          }
        }
      },

      // Lists / Navigation
      MuiListItemButton: {
        styleOverrides: {
          root: {
            '&.Mui-selected': {
              backgroundColor: base.palette.secondary.main,
              color:           base.palette.secondary.contrastText,
              '&:hover':       { backgroundColor: base.palette.secondary.dark ?? base.palette.secondary.main }
            }
          }
        }
      },
      MuiListItemIcon: { styleOverrides: { root: { color: base.palette.text.secondary, minWidth: base.spacing(5) } } },
      MuiTypography:   { styleOverrides: { root: { color: base.palette.text.primary } } },

      // Tables — use theme callback so table surfaces always match theme (no white bg in dark mode)
      MuiTableContainer: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({
            backgroundColor: theme.palette.background.paper,
            color: theme.palette.text.primary,
          }),
        },
      },
      MuiTable: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({
            '& td, & th': { borderColor: theme.palette.divider },
          }),
        },
      },
      MuiTableHead: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({
            backgroundColor: theme.palette.background.paper,
            '& .MuiTableCell-head': {
              backgroundColor: theme.palette.background.paper,
              color: theme.palette.text.primary,
              fontWeight: 600,
            },
          }),
        },
      },
      MuiTableBody: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({
            backgroundColor: theme.palette.background.paper,
          }),
        },
      },
      MuiTableRow: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({
            backgroundColor: theme.palette.background.paper,
            '&:nth-of-type(odd)': { backgroundColor: theme.palette.action.hover },
            '&:hover': { backgroundColor: theme.palette.action.hover },
          }),
        },
      },
      MuiTableCell: {
        styleOverrides: {
          head: ({ theme }: { theme: Theme }) => ({
            backgroundColor: theme.palette.background.paper,
            color: theme.palette.text.primary,
            fontWeight: 600,
          }),
          body: ({ theme }: { theme: Theme }) => ({
            backgroundColor: 'inherit',
            color: theme.palette.text.primary,
          }),
          root: ({ theme }: { theme: Theme }) => ({
            color: theme.palette.text.primary,
            borderBottom: `1px solid ${theme.palette.divider}`,
          }),
        },
      },

      // Dialogs & Tooltips
      MuiDialog: {
        styleOverrides: {
          paper: ({ theme }: { theme: Theme }) => ({
            backgroundColor: theme.palette.background.paper,
            padding: theme.spacing(2),
          }),
        },
      },
      MuiDialogTitle:   { styleOverrides: { root: { fontWeight: 600 } } },
      MuiSnackbarContent: { styleOverrides: { root: { backgroundColor: base.palette.grey[800], color: base.palette.common.white } } },
      MuiTooltip:       { styleOverrides: { tooltip: { backgroundColor: base.palette.grey[700], fontSize: '0.875rem' } } },

      // Form controls
      MuiFormLabel:     { styleOverrides: { root: { color: base.palette.text.secondary, '&.Mui-focused': { color: base.palette.primary.main } } } },
      MuiOutlinedInput: { styleOverrides: { notchedOutline: { borderColor: base.palette.divider }, root: { '&:hover .MuiOutlinedInput-notchedOutline': { borderColor: base.palette.text.primary }, '&.Mui-focused .MuiOutlinedInput-notchedOutline': { borderColor: base.palette.primary.main } } } },
      MuiInputLabel:    { styleOverrides: { root: { color: base.palette.text.secondary, '&.Mui-focused': { color: base.palette.primary.main } } } },
      // Select/Menu: disable scroll lock so dropdown closes on outside click (avoids soft-lock).
      MuiSelect: {
        defaultProps: {
          MenuProps: { disableScrollLock: true },
        },
      },

      // Tabs
      MuiTabs: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({
            backgroundColor: theme.palette.background.paper,
          }),
          indicator: ({ theme }: { theme: Theme }) => ({
            backgroundColor: theme.palette.primary.main,
          }),
        },
      },
      MuiTab: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({
            textTransform: 'none',
            '&.Mui-selected': { color: theme.palette.primary.main },
          }),
        },
      },

      // Data grid — theme callback so grid surfaces match theme
      MuiDataGrid: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({
            border: 0,
            backgroundColor: theme.palette.background.paper,
            color: theme.palette.text.primary,
            '& .MuiDataGrid-cell': { borderBottom: `1px solid ${theme.palette.divider}` },
          }),
        },
      },
      MuiDataGridColumnHeaders: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({
            backgroundColor: theme.palette.background.default,
            borderBottom: `1px solid ${theme.palette.divider}`,
          }),
        },
      },
      MuiDataGridFooterContainer: {
        styleOverrides: {
          root: ({ theme }: { theme: Theme }) => ({
            backgroundColor: theme.palette.background.default,
            borderTop: `1px solid ${theme.palette.divider}`,
          }),
        },
      },
    }
  })
}
