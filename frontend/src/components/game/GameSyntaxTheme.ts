import type { CSSProperties } from 'react'

/**
 * GameSyntaxTheme — Prism syntax-highlighter theme using GameTheme CSS vars.
 *
 * `react-syntax-highlighter` (Prism mode) takes a JS object whose values are
 * passed through as inline `style` props. By setting those values to CSS
 * variable references (`var(--game-foo)`), the highlighter automatically
 * tracks preset changes — switch from `midnight` to `aurora` and the code
 * blocks recolor with the rest of the page, no remount required.
 *
 * Usage:
 *   import { gameSyntaxTheme } from '@/components/game/GameSyntaxTheme'
 *   <SyntaxHighlighter style={gameSyntaxTheme} ... />
 *
 * The shape mirrors the `vscDarkPlus` / `oneLight` themes that ship with
 * `react-syntax-highlighter/dist/esm/styles/prism`, so it can be a drop-in
 * replacement.
 */

type SyntaxThemeStyle = Record<string, CSSProperties>

export const gameSyntaxTheme: SyntaxThemeStyle = {
  'code[class*="language-"]': {
    color: 'var(--game-text-primary, #f5f7ff)',
    background: 'transparent',
    fontFamily:
      'var(--game-font-body), "JetBrains Mono", "Fira Code", Menlo, Consolas, monospace',
    fontSize: '0.85em',
    textAlign: 'left',
    whiteSpace: 'pre',
    wordSpacing: 'normal',
    wordBreak: 'normal',
    wordWrap: 'normal',
    lineHeight: 1.5,
    tabSize: 2,
    hyphens: 'none',
  },
  'pre[class*="language-"]': {
    color: 'var(--game-text-primary, #f5f7ff)',
    background: 'var(--game-surface-dark, rgba(10, 14, 26, 0.95))',
    border: '1px solid var(--game-border-subtle, rgba(255,255,255,0.08))',
    borderRadius: 'var(--game-radius-md, 8px)',
    padding: '12px 14px',
    margin: '8px 0',
    overflow: 'auto',
    fontFamily:
      'var(--game-font-body), "JetBrains Mono", "Fira Code", Menlo, Consolas, monospace',
    fontSize: '0.85em',
    lineHeight: 1.5,
    tabSize: 2,
  },
  ':not(pre) > code[class*="language-"]': {
    color: 'var(--game-primary, #00f0ff)',
    background: 'var(--game-surface-medium, rgba(255,255,255,0.05))',
    padding: '2px 6px',
    borderRadius: 'var(--game-radius-sm, 4px)',
    border: '1px solid var(--game-border-subtle, rgba(255,255,255,0.08))',
  },

  // Comments
  comment: { color: 'var(--game-text-muted)', fontStyle: 'italic' },
  prolog: { color: 'var(--game-text-muted)' },
  doctype: { color: 'var(--game-text-muted)' },
  cdata: { color: 'var(--game-text-muted)' },

  // Punctuation
  punctuation: { color: 'var(--game-text-secondary)' },

  // Property / tag
  namespace: { opacity: 0.7 },
  property: { color: 'var(--game-info)' },
  tag: { color: 'var(--game-danger)' },
  constant: { color: 'var(--game-warning)' },
  symbol: { color: 'var(--game-warning)' },
  deleted: { color: 'var(--game-danger)' },

  // Numbers / booleans
  boolean: { color: 'var(--game-warning)' },
  number: { color: 'var(--game-warning)' },

  // Strings / chars
  selector: { color: 'var(--game-success)' },
  'attr-name': { color: 'var(--game-info)' },
  string: { color: 'var(--game-success)' },
  char: { color: 'var(--game-success)' },
  builtin: { color: 'var(--game-info)' },
  inserted: { color: 'var(--game-success)' },

  // Operators / urls
  operator: { color: 'var(--game-secondary)' },
  entity: { color: 'var(--game-secondary)', cursor: 'help' },
  url: { color: 'var(--game-secondary)' },
  '.language-css .token.string': { color: 'var(--game-success)' },
  '.style .token.string': { color: 'var(--game-success)' },

  // Keywords
  atrule: { color: 'var(--game-primary)' },
  'attr-value': { color: 'var(--game-success)' },
  keyword: { color: 'var(--game-primary)' },

  // Functions / classes
  function: { color: 'var(--game-secondary)' },
  'class-name': { color: 'var(--game-info)', fontWeight: 600 },

  // Regex / important
  regex: { color: 'var(--game-warning)' },
  important: { color: 'var(--game-danger)', fontWeight: 700 },
  variable: { color: 'var(--game-text-accent)' },

  bold: { fontWeight: 700 },
  italic: { fontStyle: 'italic' },
}

/**
 * Hook variant — returns the same theme object. Provided so consumers can
 * use `useGameSyntaxTheme()` symmetrically with other theme hooks.
 */
export function useGameSyntaxTheme(): SyntaxThemeStyle {
  return gameSyntaxTheme
}

export default gameSyntaxTheme
