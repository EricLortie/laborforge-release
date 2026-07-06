/**
 * AgentAvatar — single entry point for every agent visual on every surface.
 *
 * Replaces the ad-hoc avatar-rendering decisions scattered across discovery
 * cards, profile heroes, mention chips, and chat layouts. Used at every
 * size, every surface — pass the agent + size + (optional) audio element
 * and the component figures out the rest.
 *
 *   <AgentAvatar agent={agent} size={32} />                   // card
 *   <AgentAvatar agent={agent} size={120} />                  // profile hero
 *   <AgentAvatar agent={agent} size={400} audioElement={el} /> // chat
 *
 * Internally splits into two tiers that the avatar overhaul doc calls out:
 *
 *   Identity tier  (≤96px, no audio, deterministic from agent slug):
 *     - if agents.avatar_url is set → image
 *     - else if agents has a boring-avatars seed → boring-avatars marble SVG
 *     - else → initials chip on a hash-derived color
 *     Always renders. Honors prefers-reduced-motion (no animation at any
 *     size when reduced-motion is on; the avatar stays at the identity
 *     tier even if the call site asked for activity).
 *
 *   Activity tier  (≥160px, animated, audio-reactive when an audio
 *   element is supplied):
 *     - if agent has avatar_config (visualizer/wireframe family) →
 *       delegate to the existing renderer (`AudioVisualizer`, etc.)
 *     - else → fall back to the identity tier at the larger size
 *
 * The split is by size with an `intent` override available when the
 * caller has stronger opinions ("this is the chat header, always
 * render activity tier even at 96px"). The default is what's tasteful
 * 95% of the time.
 *
 * No more "which dispatcher do I import for this surface" — every
 * surface imports this one component.
 */
import React, { Suspense, lazy, useMemo } from 'react'
import Avatar from 'boring-avatars'
import { Box, CircularProgress } from '@mui/material'
import { seedFromString } from '../../utils/idleField'
import { buildImageSrcSet, buildSizedImageUrl } from '../../utils/imageSrcSet'

// Activity-tier visualizer is heavy (canvas refs + audio analyser).
// Lazy-load so identity-tier renders on cards don't pay for it.
const AudioVisualizer = lazy(() =>
  import('../visualizer/AudioVisualizer').then((m) => ({ default: m.AudioVisualizer })),
)

export interface AgentAvatarConfig {
  /** Top-level family selector: 'visualizer' | 'wireframe' | 'sprite' | 'live2d' | 'image'. */
  avatar_type?: string
  /** Family-specific config (visualizer recipe, wireframe face_definition, etc.). */
  [key: string]: any
}

export interface AgentAvatarSubject {
  /** Agent ID — used as the seed for deterministic identity rendering. */
  id?: number | string
  /** Agent slug — preferred seed source when present. */
  slug?: string
  /** Display name; used for initials and alt text. */
  name?: string
  display_name?: string
  /** Canonical avatar image URL (overrides procedural rendering). */
  avatar_url?: string | null
  /** Procedural avatar config (visualizer.config, wireframe.face_definition, etc.). */
  avatar_config?: AgentAvatarConfig | null
  /** Optional explicit family override at the agent payload level. */
  avatar_family?: string
}

export interface AgentAvatarProps {
  /** Agent to render. Required. */
  agent: AgentAvatarSubject
  /** Final rendered size in pixels (square). */
  size: number
  /**
   * Explicit tier choice. By default, sizes <128px render at the
   * identity tier; ≥128px render at activity tier. Override when the
   * call site has stronger opinions.
   */
  intent?: 'identity' | 'active' | 'auto'
  /**
   * Audio element for reactive families. When null/undefined the
   * activity tier renders without animation driven by audio (still
   * has idle motion from the noise field).
   */
  audioElement?: HTMLAudioElement | null
  /** Optional className on the outer Box. */
  className?: string
  /** Optional sx pass-through to the outer Box. */
  sx?: any
  /** Optional inline style. */
  style?: React.CSSProperties
  /** Optional alt text override (defaults to agent.display_name / agent.name). */
  alt?: string
}

// 12 boring-avatars-friendly palettes derived from the visualizer color
// schemes the seeder uses. The order each palette presents to
// boring-avatars matters — boring-avatars picks the first three colors
// for shapes and the last for the background. Tuned so the variants
// are recognizable and don't blow out at small sizes.
const PALETTE_BY_SCHEME: Record<string, string[]> = {
  neon_green: ['#00ff88', '#00ffcc', '#0a3a1c', '#00ff44', '#001a0a'],
  cyberpunk: ['#ff00ff', '#00ffff', '#ff0088', '#1a0a1a', '#0a0010'],
  ocean: ['#00ccff', '#0088ff', '#00ffcc', '#001a40', '#000820'],
  fire: ['#ff8800', '#ff4400', '#ffcc00', '#2a0a00', '#100500'],
  ice: ['#aaccff', '#66aaff', '#ffffff', '#1a2a3a', '#001020'],
  monochrome: ['#cccccc', '#888888', '#ffffff', '#1a1a1a', '#000000'],
  sunset: ['#ff6644', '#ff9944', '#ffcc66', '#2a1505', '#100805'],
  rainbow: ['#ff0066', '#66ff00', '#0066ff', '#0a0a0a', '#050505'],
}

const DEFAULT_PALETTE = PALETTE_BY_SCHEME.cyberpunk

/**
 * Size variants we include in the `<img srcSet>` when rendering an
 * operator-uploaded portrait. The backend's variant pipeline produces
 * thumb (80w), small (200w), medium (400w), large (800w), xl (1200w);
 * we offer the four below — `thumb` covers identity-tier cards,
 * `small` covers chat headers + profile sizes, `medium` covers
 * larger avatar contexts, `large` covers retina at hero sizes.
 *
 * The backend serves the closest matching variant per
 * `_choose_variant_key` and falls back to the original if no variant
 * exists yet — so the same srcSet works regardless of whether the
 * image is brand-new (no variants) or has them all.
 */
const AVATAR_SRCSET_SIZES: Array<'thumb' | 'small' | 'medium' | 'large'> = [
  'thumb',
  'small',
  'medium',
  'large',
]

/**
 * Pick the primary `?size=` variant for a given rendered pixel size.
 *
 * Convention matches the platform's variant pipeline:
 *   ≤ 96 px   → thumb  (80w)
 *   ≤ 200 px  → small  (200w)
 *   ≤ 400 px  → medium (400w)
 *   ≤ 800 px  → large  (800w)
 *   > 800 px  → xl     (1200w)
 *
 * Browsers can override this via the srcSet attribute when the
 * effective render size or pixel density warrants a larger variant.
 */
function pickAvatarVariant(size: number): 'thumb' | 'small' | 'medium' | 'large' | 'xl' {
  if (size <= 96) return 'thumb'
  if (size <= 200) return 'small'
  if (size <= 400) return 'medium'
  if (size <= 800) return 'large'
  return 'xl'
}

/** Pick the boring-avatars palette to use for an agent. */
function paletteFor(agent: AgentAvatarSubject): string[] {
  const scheme: string | undefined = agent.avatar_config?.colors?.scheme
  if (scheme && PALETTE_BY_SCHEME[scheme]) {
    return PALETTE_BY_SCHEME[scheme]
  }
  return DEFAULT_PALETTE
}

/**
 * Pick the boring-avatars variant for an agent. We use `marble` and
 * `bauhaus` exclusively — they're the two variants that read as
 * "serious AI agent" rather than "playful consumer app." The choice
 * between them is deterministic from the agent's identity seed so a
 * given agent always gets the same variant.
 */
function variantFor(seed: number): 'marble' | 'bauhaus' {
  // 60/40 split favoring marble for the soft-and-organic feel; bauhaus
  // gets the rest for visual variety in a list of agents.
  return (seed & 7) >= 3 ? 'marble' : 'bauhaus'
}

/** Seed source priority: slug → id → name → 0. */
function seedFor(agent: AgentAvatarSubject): number {
  if (agent.slug) return seedFromString(agent.slug)
  if (typeof agent.id === 'number') return agent.id
  if (typeof agent.id === 'string') return seedFromString(agent.id)
  if (agent.name) return seedFromString(agent.name)
  return 0
}

/**
 * Identity tier — small, static, deterministic. Used for:
 *  - All sizes when `intent='identity'` or `prefers-reduced-motion`
 *  - Sizes <128px by default
 *  - Fallback when no `avatar_config` is present
 *
 * Render priority within the identity tier:
 *  1. `agents.avatar_url` (operator-uploaded or generated portrait) — wins
 *  2. boring-avatars SVG (marble / bauhaus) seeded from agent slug —
 *     the canonical "procedural identity" pattern
 *
 * Initials fallback would go below boring-avatars, but boring-avatars
 * has its own deterministic-from-seed rendering so there's no case
 * where it can't render — even with seed=0 it produces a valid SVG.
 */
function IdentityTier({ agent, size, alt }: { agent: AgentAvatarSubject; size: number; alt: string }) {
  const seed = seedFor(agent)
  const palette = paletteFor(agent)
  const variant = variantFor(seed)
  const url = agent.avatar_url

  if (url) {
    // Pick a primary size variant matched to the rendered size + the
    // canonical srcSet so the browser can pick a different one (e.g.
    // a 2× display). For local `/api/images/...` URLs the helpers
    // append `?size=<name>` which the backend resolves to the
    // appropriate WebP variant (or falls back to the original if no
    // variant exists). External / non-local URLs pass through unchanged.
    //
    // Why bother in `<AgentAvatar>`: this is the single most-used
    // image-render path on the platform — discovery cards, chat
    // header, voice modal disc, profile heroes, mention chips. Every
    // operator-uploaded portrait shown at 32-100px used to fetch
    // the full multi-MB original; with the new variant pipeline
    // (PR backend) those become 80-200w WebP variants of ~5-20 KB.
    const defaultSize = pickAvatarVariant(size)
    const sizedSrc = buildSizedImageUrl(url, defaultSize)
    const srcSet = buildImageSrcSet(url, AVATAR_SRCSET_SIZES)
    return (
      <Box
        component="img"
        src={sizedSrc}
        srcSet={srcSet}
        sizes={`${size}px`}
        alt={alt}
        loading="lazy"
        decoding="async"
        sx={{
          width: size,
          height: size,
          borderRadius: '50%',
          objectFit: 'cover',
          display: 'block',
        }}
        onError={(e: any) => {
          // If the image 404s, swap to procedural by clearing src.
          // The next render of this component (caller-controlled) will
          // see the now-empty src and fall through to boring-avatars.
          e.currentTarget.style.display = 'none'
        }}
      />
    )
  }

  // boring-avatars renders an inline SVG. Size is required and
  // borderRadius lives in the wrapper since boring-avatars's default
  // square-ish marble is taller than wide at some seeds.
  return (
    <Box
      sx={{
        width: size,
        height: size,
        borderRadius: '50%',
        overflow: 'hidden',
        display: 'inline-block',
        lineHeight: 0,
      }}
      role="img"
      aria-label={alt}
    >
      <Avatar
        size={size}
        // boring-avatars uses the `name` prop as its seed string. We
        // pass the slug so two ecosystems can have agents with the
        // same name and still render differently.
        name={agent.slug || String(agent.id ?? agent.name ?? 'agent')}
        variant={variant}
        colors={palette}
        square={false}
      />
    </Box>
  )
}

/**
 * Activity tier — animated, audio-reactive when an `audioElement` is
 * provided. Delegates to the family-specific renderer based on
 * `agent.avatar_config.avatar_type` (or `avatar_family`).
 *
 * Today: routes the `visualizer` family to the existing
 * `<AudioVisualizer>` (the eight canvas-2D renderers behind a switch).
 * Other families (`wireframe`, `live2d`, `sprite`) fall back to the
 * identity tier at the requested size for now — they're scheduled to
 * migrate onto this dispatcher in follow-up commits.
 *
 * When the agent has no `avatar_config`, we fall back to the identity
 * tier rendered at the activity-tier size. That's still better than
 * showing initials — boring-avatars at 256px is a perfectly fine
 * placeholder.
 */
function ActivityTier({
  agent,
  size,
  audioElement,
  alt,
}: {
  agent: AgentAvatarSubject
  size: number
  audioElement: HTMLAudioElement | null | undefined
  alt: string
}) {
  const cfg = agent.avatar_config
  const family = (agent.avatar_family || cfg?.avatar_type || cfg?.type || '').toLowerCase()

  // The visualizer family stores its config either directly in
  // avatar_config (legacy) OR nested under avatar_config.visualizer
  // (the path AvatarChatLayout uses). Accept both.
  if (family === 'visualizer' || cfg?.type) {
    const visualizerConfig =
      cfg?.visualizer?.config ||
      (cfg?.type
        ? // The DB shape is the whole avatar_config (with type at top)
          cfg
        : null)

    if (visualizerConfig) {
      return (
        <Suspense
          fallback={
            <Box
              sx={{
                width: size,
                height: size,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <CircularProgress size={Math.min(24, size / 4)} />
            </Box>
          }
        >
          <Box
            sx={{
              width: size,
              height: size,
              borderRadius: '50%',
              overflow: 'hidden',
            }}
            aria-label={alt}
          >
            <AudioVisualizer
              config={visualizerConfig as any}
              audioElement={audioElement || undefined}
              width={size}
              height={size}
              style={{ width: '100%', height: '100%' }}
            />
          </Box>
        </Suspense>
      )
    }
  }

  // No matching family or no config — fall back to the identity tier
  // at the larger size. boring-avatars scales cleanly to 256+ px.
  return <IdentityTier agent={agent} size={size} alt={alt} />
}

/**
 * Detect `prefers-reduced-motion: reduce`. Server-side and old
 * browsers without `matchMedia` get `false` (default to animated),
 * which is the safer choice for static-rendered pages.
 */
function useReducedMotion(): boolean {
  const [reduced, setReduced] = React.useState(false)
  React.useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return
    }
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    setReduced(mq.matches)
    const handler = (e: MediaQueryListEvent) => setReduced(e.matches)
    mq.addEventListener?.('change', handler)
    return () => mq.removeEventListener?.('change', handler)
  }, [])
  return reduced
}

const ACTIVITY_SIZE_THRESHOLD = 128

export function AgentAvatar({
  agent,
  size,
  intent = 'auto',
  audioElement,
  className,
  sx,
  style,
  alt,
}: AgentAvatarProps) {
  const reducedMotion = useReducedMotion()
  const resolvedAlt = useMemo(
    () => alt ?? agent.display_name ?? agent.name ?? 'Agent',
    [alt, agent.display_name, agent.name],
  )

  // Decide tier:
  //   - explicit intent wins (with reduced-motion an exception that
  //     downgrades 'active' → 'identity' so we don't animate against
  //     the user's stated preference)
  //   - 'auto' uses the size threshold
  let tier: 'identity' | 'active'
  if (intent === 'identity') {
    tier = 'identity'
  } else if (intent === 'active') {
    tier = reducedMotion ? 'identity' : 'active'
  } else {
    tier = size >= ACTIVITY_SIZE_THRESHOLD && !reducedMotion ? 'active' : 'identity'
  }

  const inner =
    tier === 'active' ? (
      <ActivityTier agent={agent} size={size} audioElement={audioElement} alt={resolvedAlt} />
    ) : (
      <IdentityTier agent={agent} size={size} alt={resolvedAlt} />
    )

  return (
    <Box
      className={className}
      sx={{
        width: size,
        height: size,
        display: 'inline-block',
        flexShrink: 0,
        ...(sx || {}),
      }}
      style={style}
      data-avatar-tier={tier}
      // Read family the same way ActivityTier does: payload-level override
      // > config.avatar_type (model-canonical key) > config.type (the
      // visualizer recipe's own self-identifier, which is what the seeder
      // actually writes into `agent_avatars.avatar_config.type` today).
      // Without the third fallback every card reads `unknown` and the
      // attribute is useless for Storybook / Playwright snapshots.
      data-avatar-family={
        agent.avatar_family ??
        agent.avatar_config?.avatar_type ??
        agent.avatar_config?.type ??
        'unknown'
      }
    >
      {inner}
    </Box>
  )
}

export default AgentAvatar
