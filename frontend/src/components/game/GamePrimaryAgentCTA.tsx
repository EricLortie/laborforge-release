import React, { forwardRef } from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import MicIcon from '@mui/icons-material/Mic'
import { Avatar, type AvatarProps } from '@mui/material'
import { GameButton } from './GameButton'
import {
  GamePrimaryActionCard,
  type GamePrimaryActionCardDegraded,
  type GamePrimaryActionCardLiveSession,
  type GamePrimaryActionCardProps,
} from './GamePrimaryActionCard'

/**
 * GamePrimaryAgentCTA — agent-flavoured wrapper around `GamePrimaryActionCard`.
 *
 * Encodes the platform's CTA-is-chat objective:
 *
 *   if voice is configured and available → Voice is the primary button,
 *                                          Text chat is the smaller secondary.
 *   else                                  → Text chat is the only button.
 *
 * The component is dumb about routing — both `voice.onStart` and `text.onStart`
 * are pure callbacks. The parent decides whether `onChat` navigates to
 * `/discover/agent/:slug/chat`, opens a side-panel, etc. This keeps the
 * primitive portable across ecosystem / agent / room detail pages.
 *
 * Defaults aim for sensible "no role, no quote" rendering so a new tenant who
 * hasn't filled out their primary agent's public copy still gets a usable CTA.
 */

export interface GamePrimaryAgentCTAAgent {
  /** Agent display name — used in the default title and fallback alt-text. */
  name: string
  /** Stable identifier — used for the agent-attribute data hook. */
  slug?: string
  /** Optional resolved avatar URL. Falls back to initials. */
  avatarUrl?: string | null
  /**
   * Optional role label ("Curator", "Concierge"). When provided and no explicit
   * `eyebrow` is passed, shown as the eyebrow above the agent name.
   */
  role?: string | null
  /**
   * Public persona quote — typically the agent's `public_description`. Two
   * lines max in the rendered card; longer copy is clipped with ellipses by
   * the underlying primitive.
   */
  personaQuote?: string | null
}

export interface GamePrimaryAgentCTAVoiceConfig {
  /** Whether the voice surface is usable RIGHT NOW (config + provider check). */
  available: boolean
  /** Click handler invoked when the user picks the voice CTA. */
  onStart: () => void
  /** Optional label override — defaults to `Voice chat`. */
  label?: string
}

export interface GamePrimaryAgentCTATextConfig {
  /** Click handler invoked when the user picks the text-chat CTA. */
  onStart: () => void
  /** Optional label override — defaults to `Text chat` (with voice) or `Chat now` (without). */
  label?: string
}

export interface GamePrimaryAgentCTAProps {
  agent: GamePrimaryAgentCTAAgent
  /** Voice surface configuration. Pass `undefined` when voice is unavailable on the page. */
  voice?: GamePrimaryAgentCTAVoiceConfig
  /** Text chat surface configuration. Always required — chat is the fallback CTA. */
  text: GamePrimaryAgentCTATextConfig
  /** Optional override of the auto-generated title. */
  title?: string
  /** Semantic heading for the agent name on profile pages. */
  titleComponent?: 'h1' | 'h2' | 'h3'
  /** Optional override of the eyebrow. Defaults to the agent role when set. */
  eyebrow?: string
  /** Optional live-session pill below the action row. */
  liveSession?: GamePrimaryActionCardLiveSession
  /** Optional degraded notice strip. Action buttons remain clickable. */
  degraded?: GamePrimaryActionCardDegraded
  /**
   * When set, chat cannot currently happen (e.g. the agent's runtime `can_chat`
   * is false during provider degradation, or chat is operator-disabled). The CTA
   * then renders NO clickable chat/voice button — only the agent identity plus an
   * "unavailable" notice — so visitors aren't routed to a chat surface that can't
   * start a session. This is deliberately stronger than `degraded` (which keeps
   * buttons clickable). Leave undefined for the normal clickable CTA.
   */
  chatUnavailable?: { reason?: React.ReactNode; title?: string }
  /** Avatar size in px. Defaults to 96 for hero use. */
  avatarSize?: number
  /** When set, replaces the default initials avatar (e.g. AgentAvatar). */
  avatar?: React.ReactNode
  /** Additional Avatar props (e.g. sx overrides). */
  avatarProps?: Omit<AvatarProps, 'src' | 'alt' | 'children'>
  /** Pass-through props to the underlying card. */
  cardProps?: Pick<GamePrimaryActionCardProps, 'glowIntensity' | 'className' | 'sx' | 'agentSection'>
  /** Agent targeting id (Claude / Bot). */
  agentId?: string
}

function defaultTitle(agent: GamePrimaryAgentCTAAgent): string {
  return agent.name
}

function defaultEyebrow(
  agent: GamePrimaryAgentCTAAgent,
  explicitEyebrow?: string,
): string | undefined {
  if (explicitEyebrow !== undefined) return explicitEyebrow || undefined
  const role = (agent.role || '').trim()
  return role || undefined
}

function deriveFallbackInitials(name: string): string {
  const cleaned = name.trim()
  if (!cleaned) return '?'
  const parts = cleaned.split(/\s+/).filter(Boolean)
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase()
}

export const GamePrimaryAgentCTA = forwardRef<HTMLDivElement, GamePrimaryAgentCTAProps>(
  function GamePrimaryAgentCTA(
    {
      agent,
      voice,
      text,
      title,
      titleComponent,
      eyebrow,
      liveSession,
      degraded,
      chatUnavailable,
      avatarSize = 96,
      avatar: avatarOverride,
      avatarProps,
      cardProps,
      agentId,
    },
    ref,
  ) {
    const voiceAvailable = Boolean(voice?.available)
    const resolvedTitle = title ?? defaultTitle(agent)
    const resolvedEyebrow = defaultEyebrow(agent, eyebrow)
    const initials = deriveFallbackInitials(agent.name)

    // Avatar is rendered via plain MUI Avatar to keep the primitive self-contained.
    // Consumers that want SafeAvatar-style src-error fallback can pass their own
    // avatar node via cardProps.agentSection isn't applicable here.
    const avatar = avatarOverride ?? (
      <Avatar
        src={agent.avatarUrl ?? undefined}
        alt={agent.name}
        sx={{
          width: avatarSize,
          height: avatarSize,
          fontFamily: 'var(--game-font-heading)',
          fontWeight: 700,
          fontSize: avatarSize * 0.36,
          background: 'color-mix(in srgb, var(--game-primary) 14%, var(--game-surface-dark))',
          color: 'var(--game-primary)',
          border: '2px solid color-mix(in srgb, var(--game-primary) 36%, var(--game-border-medium))',
          boxShadow: '0 0 24px var(--game-primary-glow)',
        }}
        {...avatarProps}
      >
        {initials}
      </Avatar>
    )
    const voiceLabel = voice?.label ?? 'Voice chat'
    const textLabel = text.label ?? (voiceAvailable ? 'Text chat' : 'Chat now')

    // When chat can't currently happen we render NO clickable chat/voice button
    // — only the agent identity and an "unavailable" notice — so visitors aren't
    // routed to a chat surface that can't start a session. This is the deliberate
    // difference from the `degraded` strip, where buttons stay clickable and the
    // chat page owns the failure UX after the click.
    const chatIsUnavailable = Boolean(chatUnavailable)

    const voiceButton =
      voice && voiceAvailable && !chatIsUnavailable ? (
        <GameButton
          variant="primary"
          size="lg"
          startIcon={<MicIcon />}
          onClick={voice.onStart}
          agentId={agentId ? `${agentId}-voice` : 'primary-agent-cta-voice'}
          agentAction="start-voice-chat"
        >
          {voiceLabel}
        </GameButton>
      ) : null

    const textButton = chatIsUnavailable ? null : (
      <GameButton
        variant={voiceAvailable ? 'ghost' : 'primary'}
        size={voiceAvailable ? 'md' : 'lg'}
        startIcon={<ChatIcon />}
        onClick={text.onStart}
        agentId={agentId ? `${agentId}-chat` : 'primary-agent-cta-chat'}
        agentAction="start-text-chat"
      >
        {textLabel}
      </GameButton>
    )

    // A chat-unavailable notice takes precedence over any caller-supplied
    // `degraded` strip (we're already explaining why there's no button).
    const resolvedDegraded = chatUnavailable
      ? {
          title: chatUnavailable.title ?? 'Chat unavailable',
          detail: chatUnavailable.reason,
          severity: 'warning' as const,
          collapseKey: agentId
            ? `${agentId}-chat-unavailable`
            : 'primary-agent-cta-chat-unavailable',
        }
      : degraded

    return (
      <GamePrimaryActionCard
        ref={ref}
        avatar={avatar}
        eyebrow={resolvedEyebrow}
        title={resolvedTitle}
        titleComponent={titleComponent}
        description={agent.personaQuote ?? undefined}
        primaryAction={voiceButton ?? textButton ?? undefined}
        secondaryAction={voiceButton ? textButton : undefined}
        liveSession={liveSession}
        degraded={resolvedDegraded}
        agentId={agentId}
        glowIntensity={cardProps?.glowIntensity ?? 'medium'}
        className={cardProps?.className}
        sx={cardProps?.sx}
        agentSection={cardProps?.agentSection}
      />
    )
  },
)

export default GamePrimaryAgentCTA
