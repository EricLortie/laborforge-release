/**
 * LaborForge MUI-backed ComponentLibrary for @mcp-ui/client Remote-DOM.
 *
 * When an MCP server emits a resource with MIME
 *   application/vnd.mcp-ui.remote-dom+javascript; framework=react
 * the server's script runs in a sandboxed Web Worker (inside a sandboxed
 * iframe) and declares elements like ``<ui-button label="Save"/>``.
 * This library maps those `ui-*` tag names to LaborForge-themed MUI
 * components so tool-emitted UIs render as native parts of the chat UI
 * instead of foreign iframes.
 *
 * Security model
 * --------------
 * Only the props listed in each element's ``propMapping`` are forwarded
 * from the remote code to the host component. We deliberately DO NOT
 * expose:
 *   - `sx`, `component`, `className` (styling override vectors)
 *   - `dangerouslySetInnerHTML` (XSS vector)
 *   - function-valued props (untrusted code execution in host context)
 * Every host component below receives a restricted prop bag and filters
 * enum values before forwarding to MUI, so a malicious remote cannot
 * feed `variant="<script>..."` or `color="sx:url(javascript:...)"`.
 *
 * Tag-name convention
 * -------------------
 * We keep the conventional `ui-*` tag names used by the upstream
 * `basicComponentLibrary` so existing third-party remote-dom snippets
 * can render in LaborForge without changes. We also add a couple of
 * extension elements (`ui-card`, `ui-alert`, `ui-chip`, `ui-divider`)
 * behind the same naming style. Authors emitting UI for LaborForge
 * should document which tag names they use.
 */

import React from 'react'
import {
  Alert,
  type AlertColor,
  Box,
  Button,
  type ButtonPropsColorOverrides,
  Card,
  CardContent,
  Divider,
  Stack,
  Typography,
  type TypographyProps
} from '@mui/material'
import type {
  ComponentLibrary,
  RemoteElementConfiguration,
} from '@mcp-ui/client'
import { GameChip } from '../game'

// ---------------------------------------------------------------------------
// Helpers: prop/enum sanitization
// ---------------------------------------------------------------------------

/** Clamp an untrusted value to a closed set of allowed strings. */
function oneOf<T extends string>(value: unknown, allowed: readonly T[], fallback: T): T {
  return typeof value === 'string' && (allowed as readonly string[]).includes(value)
    ? (value as T)
    : fallback
}

/** Boolean coercion that tolerates "true"/"false" strings from HTML attrs. */
function boolAttr(value: unknown): boolean {
  if (typeof value === 'boolean') return value
  if (value === 'true' || value === '' || value === 1) return true
  return false
}

/** Truncate an untrusted string to a hard max so a remote can't flood the DOM. */
const MAX_TEXT_LEN = 10_000
function safeText(value: unknown): string {
  if (value == null) return ''
  const str = String(value)
  return str.length > MAX_TEXT_LEN ? str.slice(0, MAX_TEXT_LEN) + '…' : str
}

// ---------------------------------------------------------------------------
// Host components — each takes an untrusted prop bag and renders MUI
// ---------------------------------------------------------------------------

const TEXT_VARIANTS = [
  'body1', 'body2', 'subtitle1', 'subtitle2',
  'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
  'caption', 'overline',
] as const

interface MUITextProps {
  content?: unknown
  variant?: unknown
  children?: React.ReactNode
}

const MUIText: React.FC<MUITextProps> = props => {
  const variant = oneOf(props.variant, TEXT_VARIANTS, 'body1') as TypographyProps['variant']
  const text = props.content != null ? safeText(props.content) : undefined
  return (
    <Typography variant={variant} component="div">
      {text ?? props.children}
    </Typography>
  )
}

const BUTTON_VARIANTS = ['text', 'outlined', 'contained'] as const
const BUTTON_COLORS = ['primary', 'secondary', 'error', 'warning', 'info', 'success'] as const
const BUTTON_SIZES = ['small', 'medium', 'large'] as const

interface MUIButtonProps {
  label?: unknown
  variant?: unknown
  color?: unknown
  size?: unknown
  disabled?: unknown
  onPress?: () => void
}

const MUIButton: React.FC<MUIButtonProps> = props => {
  const variant = oneOf(props.variant, BUTTON_VARIANTS, 'contained')
  const color = oneOf(props.color, BUTTON_COLORS, 'primary') as keyof ButtonPropsColorOverrides | 'primary'
  const size = oneOf(props.size, BUTTON_SIZES, 'medium')
  const label = safeText(props.label)
  return (
    <Button
      variant={variant}
      color={color as any}
      size={size}
      disabled={boolAttr(props.disabled)}
      onClick={props.onPress}
    >
      {label}
    </Button>
  )
}

const STACK_DIRECTIONS = ['row', 'column', 'row-reverse', 'column-reverse'] as const

interface MUIStackProps {
  direction?: unknown
  spacing?: unknown
  align?: unknown
  justify?: unknown
  children?: React.ReactNode
}

const MUIStack: React.FC<MUIStackProps> = props => {
  const direction = oneOf(props.direction, STACK_DIRECTIONS, 'column')
  // Clamp spacing to MUI's discrete spacing multiplier 0..8.
  const spacingNum = Number(props.spacing)
  const spacing = Number.isFinite(spacingNum)
    ? Math.min(Math.max(spacingNum, 0), 8)
    : 1
  return (
    <Stack
      direction={direction}
      spacing={spacing}
      alignItems={
        typeof props.align === 'string' && props.align.length < 32
          ? props.align
          : undefined
      }
      justifyContent={
        typeof props.justify === 'string' && props.justify.length < 32
          ? props.justify
          : undefined
      }
    >
      {props.children}
    </Stack>
  )
}

interface MUIImageProps {
  src?: unknown
  alt?: unknown
  width?: unknown
  height?: unknown
}

const MUIImage: React.FC<MUIImageProps> = props => {
  // Only allow http(s) and data: images; reject javascript:/file:/etc.
  const src = typeof props.src === 'string' ? props.src : ''
  const safeSrc = /^(https?:|data:)/i.test(src) ? src : ''
  const alt = safeText(props.alt)
  const width = Number.isFinite(Number(props.width)) ? Number(props.width) : undefined
  const height = Number.isFinite(Number(props.height)) ? Number(props.height) : undefined
  if (!safeSrc) return null
  return (
    <Box
      component="img"
      src={safeSrc}
      alt={alt}
      sx={{ maxWidth: '100%', borderRadius: 1 }}
      width={width}
      height={height}
    />
  )
}

// Extension: ui-card (MUI Card with optional title)
interface MUICardProps {
  title?: unknown
  children?: React.ReactNode
}

const MUICard: React.FC<MUICardProps> = props => (
  <Card variant="outlined" sx={{ my: 1 }}>
    <CardContent>
      {props.title != null && (
        <Typography variant="subtitle1" gutterBottom>
          {safeText(props.title)}
        </Typography>
      )}
      {props.children}
    </CardContent>
  </Card>
)

// Extension: ui-alert (MUI Alert)
const ALERT_SEVERITIES = ['info', 'success', 'warning', 'error'] as const

interface MUIAlertProps {
  severity?: unknown
  title?: unknown
  message?: unknown
  children?: React.ReactNode
}

const MUIAlert: React.FC<MUIAlertProps> = props => {
  const severity = oneOf(props.severity, ALERT_SEVERITIES, 'info') as AlertColor
  return (
    <Alert severity={severity} variant="outlined" sx={{ my: 1 }}>
      {props.title != null && (
        <Typography variant="subtitle2" component="div">
          {safeText(props.title)}
        </Typography>
      )}
      {props.message != null ? safeText(props.message) : props.children}
    </Alert>
  )
}

// Extension: ui-chip (MUI Chip)
const CHIP_COLORS = ['default', 'primary', 'secondary', 'error', 'info', 'success', 'warning'] as const

interface MUIChipProps {
  label?: unknown
  color?: unknown
}

const MUIChip: React.FC<MUIChipProps> = props => {
  const color = oneOf(props.color, CHIP_COLORS, 'default')
  return <GameChip label={safeText(props.label)} color={color} size="small" sx={{ mr: 0.5 }} />
}

// Extension: ui-divider
const MUIDivider: React.FC = () => <Divider sx={{ my: 1 }} />

// ---------------------------------------------------------------------------
// ComponentLibrary — named "basic" so upstream snippets that expect the
// default library get our MUI theme automatically. Remote authors still
// opt-in by emitting `application/vnd.mcp-ui.remote-dom+javascript;
// framework=react` resources with the conventional tag names.
// ---------------------------------------------------------------------------

export const laborforgeMuiLibrary: ComponentLibrary = {
  name: 'basic',
  elements: [
    {
      tagName: 'ui-text',
      component: MUIText as any,
      propMapping: { content: 'content', variant: 'variant' },
      eventMapping: {},
    },
    {
      tagName: 'ui-button',
      component: MUIButton as any,
      propMapping: {
        label: 'label',
        variant: 'variant',
        color: 'color',
        size: 'size',
        disabled: 'disabled',
      },
      eventMapping: { press: 'onPress' },
    },
    {
      tagName: 'ui-stack',
      component: MUIStack as any,
      propMapping: {
        direction: 'direction',
        spacing: 'spacing',
        align: 'align',
        justify: 'justify',
      },
      eventMapping: {},
    },
    {
      tagName: 'ui-image',
      component: MUIImage as any,
      propMapping: { src: 'src', alt: 'alt', width: 'width', height: 'height' },
      eventMapping: {},
    },
    {
      tagName: 'ui-card',
      component: MUICard as any,
      propMapping: { title: 'title' },
      eventMapping: {},
    },
    {
      tagName: 'ui-alert',
      component: MUIAlert as any,
      propMapping: { severity: 'severity', title: 'title', message: 'message' },
      eventMapping: {},
    },
    {
      tagName: 'ui-chip',
      component: MUIChip as any,
      propMapping: { label: 'label', color: 'color' },
      eventMapping: {},
    },
    {
      tagName: 'ui-divider',
      component: MUIDivider as any,
      propMapping: {},
      eventMapping: {},
    },
  ],
}

/**
 * Remote-element configurations declaring which attributes/events each
 * tag accepts on the remote side. Passed to ``UIResourceRenderer`` so
 * `@remote-dom` knows how to serialize the tree to/from the Worker.
 */
export const laborforgeRemoteElements: RemoteElementConfiguration[] = [
  {
    tagName: 'ui-text',
    remoteAttributes: ['content', 'variant'],
  },
  {
    tagName: 'ui-button',
    remoteAttributes: ['label', 'variant', 'color', 'size', 'disabled'],
    remoteEvents: ['press'],
  },
  {
    tagName: 'ui-stack',
    remoteAttributes: ['direction', 'spacing', 'align', 'justify'],
  },
  {
    tagName: 'ui-image',
    remoteAttributes: ['src', 'alt', 'width', 'height'],
  },
  {
    tagName: 'ui-card',
    remoteAttributes: ['title'],
  },
  {
    tagName: 'ui-alert',
    remoteAttributes: ['severity', 'title', 'message'],
  },
  {
    tagName: 'ui-chip',
    remoteAttributes: ['label', 'color'],
  },
  {
    tagName: 'ui-divider',
    remoteAttributes: [],
  },
]
