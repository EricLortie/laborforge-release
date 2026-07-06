import React from 'react'
import { Box, Container, Grid, Typography } from '@mui/material'

import {
  GameButton,
  GameCard,
  motion,
  staggerContainerVariants,
  staggerItemVariants,
} from '../../game'
import { resolveIcon } from '../../../lib/pages/icons'
import type {
  AlignmentSection as AlignmentDescriptor,
  ArchitectureSection as ArchitectureDescriptor,
  CtaSection as CtaDescriptor,
  FeatureTile,
  StatementSection as StatementDescriptor,
  UseCasesSection as UseCasesDescriptor,
} from '../../../lib/pages/types'
import type { SectionContext } from '../../../lib/pages/context'

/**
 * Static editorial bands. Fully prop-driven (the most seedable section types).
 * Markup moved verbatim from the old LandingPage; intros that shared a
 * Container with their body are inlined here rather than using SectionIntro, to
 * preserve the exact DOM.
 */

/** Large use-case tile (icon chip + title + description) in a GameCard. */
function UseCaseTile({ tile }: { tile: FeatureTile }) {
  const color = (typeof tile.color === 'string' && tile.color) || '#00f0ff'
  return (
    <GameCard
      variant="default"
      size="md"
      interactive
      glowIntensity="subtle"
      glowColor={color}
      sx={{ height: '100%' }}
    >
      <Box
        sx={{
          width: 60,
          height: 60,
          borderRadius: 2,
          bgcolor: `${color}20`,
          border: '1px solid',
          borderColor: `${color}40`,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          mb: 2,
          color,
        }}
      >
        {resolveIcon(tile.icon, { fontSize: 36 })}
      </Box>
      <Typography
        variant="h6"
        sx={{
          fontWeight: 600,
          mb: 1,
          color: 'var(--game-text-primary, #fff)',
          fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
        }}
      >
        {tile.title}
      </Typography>
      <Typography
        variant="body2"
        sx={{
          color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.7))',
          lineHeight: 1.6,
          fontFamily: 'var(--game-font-body, "Inter", sans-serif)',
        }}
      >
        {tile.description}
      </Typography>
    </GameCard>
  )
}

export function UseCasesSection({ section }: { section: UseCasesDescriptor; ctx: SectionContext }) {
  const { intro, rows } = section.props
  return (
    <Box sx={{ py: 10 }}>
      <Container maxWidth="lg">
        <Typography
          variant="h3"
          sx={{
            textAlign: 'center',
            fontWeight: 700,
            mb: 2,
            fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
            color: 'var(--game-text-primary, #fff)',
            letterSpacing: '0.05em',
          }}
        >
          {intro.heading}
        </Typography>
        {intro.subheading && (
          <Typography
            sx={{
              textAlign: 'center',
              color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.7))',
              mb: 6,
              maxWidth: 700,
              mx: 'auto',
              fontFamily: 'var(--game-font-body, "Inter", sans-serif)',
            }}
          >
            {intro.subheading}
          </Typography>
        )}

        {rows.map((row, rowIdx) => (
          <Grid
            key={rowIdx}
            container
            spacing={3}
            sx={rowIdx < rows.length - 1 ? { mb: 3 } : undefined}
            component={motion.div}
            variants={staggerContainerVariants}
            initial="hidden"
            whileInView="visible"
            viewport={{ once: true, margin: '-100px' }}
          >
            {row.map((tile, i) => (
              <Grid item xs={12} sm={6} md={3} key={i} component={motion.div} variants={staggerItemVariants}>
                <UseCaseTile tile={tile} />
              </Grid>
            ))}
          </Grid>
        ))}
      </Container>
    </Box>
  )
}

export function StatementSection({ section }: { section: StatementDescriptor; ctx: SectionContext }) {
  const { eyebrow, segments, lead } = section.props
  return (
    <Box
      sx={{
        py: { xs: 8, md: 12 },
        textAlign: 'center',
        borderTop: '1px solid',
        borderBottom: '1px solid',
        borderColor: 'rgba(255, 255, 255, 0.05)',
        bgcolor: 'rgba(0, 0, 0, 0.3)',
      }}
    >
      <Container maxWidth="md">
        {eyebrow && (
          <Typography
            sx={{
              fontFamily: 'var(--game-font-display, "Orbitron", sans-serif)',
              fontSize: { xs: '0.9rem', md: '1rem' },
              color: 'var(--game-text-muted, rgba(255, 255, 255, 0.4))',
              letterSpacing: '0.3em',
              textTransform: 'uppercase',
              mb: 2,
            }}
          >
            {eyebrow}
          </Typography>
        )}
        <Typography
          sx={{
            fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
            fontSize: { xs: '1.5rem', md: '2rem' },
            fontWeight: 600,
            color: 'var(--game-text-primary, #fff)',
            lineHeight: 1.4,
          }}
        >
          {segments.map((seg, i) => (
            <React.Fragment key={i}>
              <Box component="span" sx={seg.color ? { color: seg.color } : undefined}>
                {seg.text}
              </Box>
              {i < segments.length - 1 ? ' ' : null}
            </React.Fragment>
          ))}
        </Typography>
        {lead && (
          <Typography
            sx={{
              fontFamily: 'var(--game-font-body, "Inter", sans-serif)',
              fontSize: { xs: '1rem', md: '1.1rem' },
              color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.6))',
              mt: 2,
            }}
          >
            {lead}
          </Typography>
        )}
      </Container>
    </Box>
  )
}

/** Small horizontal feature item in the architecture strip. */
function ArchFeatureItem({ tile }: { tile: FeatureTile }) {
  const color = (typeof tile.color === 'string' && tile.color) || '#00f0ff'
  return (
    <Box
      component={motion.div}
      variants={staggerItemVariants}
      sx={{
        p: 2,
        borderRadius: 2,
        bgcolor: 'rgba(255, 255, 255, 0.02)',
        border: '1px solid',
        borderColor: 'rgba(255, 255, 255, 0.06)',
        display: 'flex',
        alignItems: 'center',
        gap: 1.5,
        transition: 'all 0.2s ease',
        '&:hover': {
          borderColor: `${color}40`,
          bgcolor: `${color}08`,
        },
      }}
    >
      <Box
        sx={{
          width: 36,
          height: 36,
          borderRadius: 1.5,
          bgcolor: `${color}15`,
          border: '1px solid',
          borderColor: `${color}30`,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          color,
          flexShrink: 0,
        }}
      >
        {resolveIcon(tile.icon, { fontSize: 24 })}
      </Box>
      <Box sx={{ minWidth: 0 }}>
        <Typography
          sx={{
            fontWeight: 600,
            fontSize: '0.85rem',
            color: 'var(--game-text-primary, #fff)',
            fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
            lineHeight: 1.2,
          }}
        >
          {tile.title}
        </Typography>
        <Typography
          sx={{
            fontSize: '0.7rem',
            color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.5))',
            fontFamily: 'var(--game-font-body, "Inter", sans-serif)',
            lineHeight: 1.3,
          }}
        >
          {tile.description}
        </Typography>
      </Box>
    </Box>
  )
}

export function ArchitectureSection({
  section,
  ctx,
}: {
  section: ArchitectureDescriptor
  ctx: SectionContext
}) {
  const { intro, features, footnote, artifact, cta } = section.props
  return (
    <Box sx={{ py: 8, bgcolor: 'var(--game-surface-medium, rgba(15, 20, 30, 0.85))' }}>
      <Container maxWidth="lg">
        <Typography
          variant="h3"
          sx={{
            textAlign: 'center',
            fontWeight: 700,
            mb: 2,
            fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
            color: 'var(--game-text-primary, #fff)',
            letterSpacing: '0.05em',
          }}
        >
          {intro.heading}
        </Typography>
        {intro.subheading && (
          <Typography
            sx={{
              textAlign: 'center',
              color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.7))',
              mb: 5,
              maxWidth: 920,
              mx: 'auto',
              fontFamily: 'var(--game-font-body, "Inter", sans-serif)',
            }}
          >
            {intro.subheading}
          </Typography>
        )}

        {/* Horizontal Feature Strip */}
        <Box
          component={motion.div}
          variants={staggerContainerVariants}
          initial="hidden"
          whileInView="visible"
          viewport={{ once: true, margin: '-100px' }}
          sx={{
            display: 'grid',
            gridTemplateColumns: { xs: 'repeat(2, 1fr)', md: 'repeat(4, 1fr)' },
            gap: 2,
            mb: 4,
          }}
        >
          {features.map((tile, i) => (
            <ArchFeatureItem key={i} tile={tile} />
          ))}
        </Box>

        {footnote && (
          <Typography
            sx={{
              textAlign: 'center',
              mt: 3,
              fontSize: '0.85rem',
              color: 'var(--game-text-muted, rgba(255, 255, 255, 0.45))',
              fontFamily: 'var(--game-font-body, "Inter", sans-serif)',
            }}
          >
            {footnote}
          </Typography>
        )}

        {/* Agents-as-code: one real artifact beats a tile of claims */}
        {artifact && (
          <Box
            sx={{
              mt: 6,
              mb: 5,
              display: 'grid',
              gridTemplateColumns: { xs: '1fr', md: '5fr 7fr' },
              gap: { xs: 3, md: 5 },
              alignItems: 'center',
            }}
          >
            <Box>
              <Typography
                variant="h5"
                sx={{
                  fontWeight: 700,
                  mb: 1.5,
                  color: 'var(--game-text-primary, #fff)',
                  fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
                  letterSpacing: '0.04em',
                }}
              >
                {artifact.heading}
              </Typography>
              <Typography
                variant="body2"
                sx={{
                  color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.7))',
                  lineHeight: 1.7,
                  fontFamily: 'var(--game-font-body, "Inter", sans-serif)',
                  mb: 2,
                }}
              >
                {artifact.body}
              </Typography>
              {artifact.cta && (
                <GameButton
                  variant="ghost"
                  size="sm"
                  startIcon={resolveIcon(artifact.cta.icon)}
                  onClick={() => ctx.navigate(artifact.cta!.to)}
                >
                  {artifact.cta.label}
                </GameButton>
              )}
            </Box>
            <Box
              component="pre"
              aria-label={artifact.codeLabel ?? 'Code excerpt'}
              sx={{
                m: 0,
                p: { xs: 2, md: 2.5 },
                borderRadius: 2,
                bgcolor: 'rgba(0, 0, 0, 0.45)',
                border: '1px solid rgba(255, 255, 255, 0.08)',
                color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.75))',
                fontFamily: '"JetBrains Mono", "Fira Code", monospace',
                fontSize: { xs: '0.72rem', md: '0.8rem' },
                lineHeight: 1.65,
                overflowX: 'auto',
                whiteSpace: 'pre',
              }}
            >
              {artifact.code}
            </Box>
          </Box>
        )}

        {cta && (
          <Box sx={{ textAlign: 'center' }}>
            <GameButton
              variant="secondary"
              size="lg"
              startIcon={resolveIcon(cta.icon)}
              onClick={() => ctx.navigate(cta.to)}
            >
              {cta.label}
            </GameButton>
          </Box>
        )}
      </Container>
    </Box>
  )
}

export function AlignmentSection({ section }: { section: AlignmentDescriptor; ctx: SectionContext }) {
  const { eyebrow, headline, paragraphs } = section.props
  return (
    <Box
      sx={{
        py: { xs: 10, md: 14 },
        textAlign: 'center',
        bgcolor: 'var(--game-surface-dark, rgba(10, 12, 18, 0.95))',
      }}
    >
      <Container maxWidth="sm">
        {eyebrow && (
          <Typography
            sx={{
              fontFamily: 'var(--game-font-display, "Orbitron", sans-serif)',
              fontSize: { xs: '0.8rem', md: '0.9rem' },
              color: 'var(--game-text-muted, rgba(255, 255, 255, 0.4))',
              letterSpacing: '0.3em',
              textTransform: 'uppercase',
              mb: 3,
            }}
          >
            {eyebrow}
          </Typography>
        )}

        <Typography
          component={motion.div}
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true }}
          sx={{
            fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
            fontSize: { xs: '1.4rem', md: '1.8rem' },
            fontWeight: 600,
            color: 'var(--game-text-primary, #fff)',
            lineHeight: 1.5,
            mb: 3,
          }}
        >
          {headline}
        </Typography>

        {paragraphs.map((para, i) => (
          <Typography
            key={i}
            component={motion.div}
            initial={{ opacity: 0, y: 20 }}
            whileInView={{ opacity: 1, y: 0 }}
            viewport={{ once: true }}
            transition={{ delay: (i + 1) * 0.1 }}
            sx={{
              fontFamily: 'var(--game-font-body, "Inter", sans-serif)',
              fontSize: { xs: '0.95rem', md: '1.05rem' },
              color:
                i === 0
                  ? 'var(--game-text-muted, rgba(255, 255, 255, 0.5))'
                  : 'var(--game-text-secondary, rgba(255, 255, 255, 0.65))',
              lineHeight: i === 0 ? 1.6 : 1.7,
              mb: i < paragraphs.length - 1 ? 3 : 0,
            }}
          >
            {para}
          </Typography>
        ))}
      </Container>
    </Box>
  )
}

export function CtaSection({ section, ctx }: { section: CtaDescriptor; ctx: SectionContext }) {
  const { heading, body, cta } = section.props
  return (
    <Box
      sx={{
        py: 12,
        textAlign: 'center',
        position: 'relative',
        overflow: 'hidden',
        bgcolor: 'var(--game-surface-dark, rgba(10, 12, 18, 0.95))',
      }}
    >
      <Box
        sx={{
          position: 'absolute',
          inset: 0,
          background:
            'radial-gradient(ellipse at 50% 100%, rgba(0, 240, 255, 0.2) 0%, transparent 60%)',
        }}
      />
      <Container maxWidth="sm" sx={{ position: 'relative', zIndex: 1 }}>
        <Typography
          variant="h3"
          sx={{
            fontWeight: 700,
            mb: 2,
            fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
            color: 'var(--game-text-primary, #fff)',
            letterSpacing: '0.05em',
          }}
        >
          {heading}
        </Typography>
        <Typography
          sx={{
            color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.7))',
            mb: 4,
            fontSize: '1.1rem',
            fontFamily: 'var(--game-font-body, "Inter", sans-serif)',
          }}
        >
          {body}
        </Typography>
        <GameButton
          variant="primary"
          size="lg"
          startIcon={resolveIcon(cta.icon)}
          onClick={() => ctx.navigate(cta.to)}
          glow={Boolean(cta.glowColor)}
          glowColor={cta.glowColor}
        >
          {cta.label}
        </GameButton>
      </Container>
    </Box>
  )
}
