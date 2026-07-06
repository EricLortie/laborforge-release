import React, { useEffect, useMemo, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import {
  Alert,
  AlertTitle,
  Box,
  Collapse,
  IconButton
} from '@mui/material'


export interface DismissibleCalloutProps {
  /** Stable key for local dismissal persistence */
  storageKey: string
  /** Optional title shown above the body */
  title?: string
  /** Main callout content */
  children: React.ReactNode
  /** Visual severity */
  severity?: 'info' | 'warning' | 'error' | 'success'
  /** Whether the callout is dismissible */
  dismissible?: boolean
  /** Initial visibility (ignored if dismissed state exists) */
  defaultVisible?: boolean
  /** Extra styling */
  sx?: any
}

function getStorageKey(storageKey: string) {
  return `dismissed:${storageKey}`
}

export function DismissibleCallout({
  storageKey,
  title,
  children,
  severity = 'info',
  dismissible = true,
  defaultVisible = true,
  sx,
}: DismissibleCalloutProps) {
  const persistedKey = useMemo(() => getStorageKey(storageKey), [storageKey])

  const [visible, setVisible] = useState<boolean>(() => {
    try {
      const raw = localStorage.getItem(persistedKey)
      if (raw === '1') return false
      if (raw === '0') return true
    } catch {
      // ignore (best-effort persistence)
    }
    return defaultVisible
  })

  useEffect(() => {
    // If key changes (rare), re-hydrate best-effort.
    try {
      const raw = localStorage.getItem(persistedKey)
      if (raw === '1') setVisible(false)
      if (raw === '0') setVisible(true)
    } catch {
      // ignore
    }
  }, [persistedKey])

  const handleDismiss = () => {
    if (!dismissible) return
    setVisible(false)
    try {
      localStorage.setItem(persistedKey, '1')
    } catch {
      // ignore
    }
  }

  return (
    <Box sx={sx}>
      <Collapse in={visible}>
        <Alert
          severity={severity}
          sx={{
            borderRadius: 2,
            alignItems: 'flex-start',
            '& .MuiAlert-message': { width: '100%' },
          }}
          action={
            dismissible ? (
              <IconButton
                aria-label="dismiss"
                size="small"
                color="inherit"
                onClick={handleDismiss}
              >
                <CloseIcon fontSize="small" />
              </IconButton>
            ) : undefined
          }
        >
          {title ? <AlertTitle sx={{ mb: 0.5 }}>{title}</AlertTitle> : null}
          {children}
        </Alert>
      </Collapse>
    </Box>
  )
}

