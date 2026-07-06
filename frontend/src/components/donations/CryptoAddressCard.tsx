import React, { useState } from 'react'
import CheckIcon from '@mui/icons-material/Check'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import { Box, Stack, Typography } from '@mui/material'
import { QRCodeSVG } from 'qrcode.react'
import { GameButton, GameCard } from '../game'

export interface CryptoAddressCardProps {
  /** Display name, e.g. "Bitcoin" or "Ethereum (mainnet)". */
  name: string
  /** The wallet address copied to the clipboard. */
  walletAddress: string
  /** Optional payment URI (BIP-21 / EIP-681 / Solana Pay) encoded in the QR;
   *  falls back to the bare address when absent. */
  qrCodeUri?: string | null
  /** Optional chain hint, e.g. "ethereum:1". */
  chain?: string | null
  /** Optional accent color (provider.color). */
  color?: string | null
}

/**
 * A single crypto wallet a donor can send to directly: QR + copyable address.
 * Generic and reusable anywhere an on-chain destination needs to be shown
 * (donate page, tenant settings preview, agent payout addresses, ...).
 */
export default function CryptoAddressCard({
  name,
  walletAddress,
  qrCodeUri,
  chain,
  color,
}: CryptoAddressCardProps) {
  const [copied, setCopied] = useState(false)
  const accent = color || 'var(--game-primary)'
  const qrValue = qrCodeUri || walletAddress

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(walletAddress)
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    } catch {
      // Clipboard blocked (insecure context / permissions) — the address is
      // still selectable on screen, so this is a non-fatal best-effort.
    }
  }

  return (
    <GameCard variant="outlined" size="md" glowColor={accent}>
      <Stack direction="row" spacing={2} alignItems="center">
        {/* QR needs a light quiet-zone to scan against the dark arcade bg */}
        <Box sx={{ background: '#fff', p: 1, borderRadius: '8px', lineHeight: 0, flexShrink: 0 }}>
          <QRCodeSVG value={qrValue} size={72} />
        </Box>
        <Stack spacing={0.5} sx={{ minWidth: 0, flex: 1 }}>
          <Typography sx={{ fontFamily: '"Rajdhani", sans-serif', fontWeight: 600, color: accent }}>
            {name}
            {chain && (
              <Typography
                component="span"
                sx={{ ml: 1, fontSize: '0.7rem', color: 'var(--game-text-muted)' }}
              >
                {chain}
              </Typography>
            )}
          </Typography>
          <Typography
            title={walletAddress}
            sx={{
              fontFamily: 'monospace',
              fontSize: '0.8rem',
              color: 'var(--game-text-secondary)',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {walletAddress}
          </Typography>
          <Box>
            <GameButton
              variant="secondary"
              size="sm"
              startIcon={copied ? <CheckIcon /> : <ContentCopyIcon />}
              onClick={handleCopy}
            >
              {copied ? 'Copied' : 'Copy address'}
            </GameButton>
          </Box>
        </Stack>
      </Stack>
    </GameCard>
  )
}
