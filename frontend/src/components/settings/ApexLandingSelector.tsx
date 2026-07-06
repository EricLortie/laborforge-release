import React from 'react'
import {
  Alert,
  CircularProgress,
  FormControl,
  MenuItem,
  Paper,
  Select,
  Typography,
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from '../../api'

interface LandingOption {
  slug: string
  name: string
  has_landing: boolean
}

interface LandingPointerResponse {
  active_ecosystem_slug: string
  options: LandingOption[]
}

/**
 * Superadmin control: choose which platform ecosystem's landing serves the
 * apex (laborforge.io). Writes `admin.settings.active_landing_ecosystem` via
 * the platform landing-ecosystem endpoint. See docs/architecture/DYNAMIC_PAGES.md.
 *
 * Self-contained (own fetch + mutation) so it drops into the system settings
 * page without touching the shared settings form. The endpoints require
 * superuser + admin ecosystem, which is the context of this page.
 */
export default function ApexLandingSelector() {
  const queryClient = useQueryClient()
  const [message, setMessage] = React.useState<{ type: 'success' | 'error'; text: string } | null>(
    null,
  )

  const { data, isLoading, isError } = useQuery({
    queryKey: ['platform-landing-ecosystem'],
    queryFn: async (): Promise<LandingPointerResponse> => {
      const res = await api.get('/api/settings/platform/landing-ecosystem')
      return res.data
    },
  })

  const mutation = useMutation({
    mutationFn: async (slug: string) => {
      const res = await api.put('/api/settings/platform/landing-ecosystem', {
        ecosystem_slug: slug,
      })
      return res.data
    },
    onSuccess: (_result, slug) => {
      setMessage({ type: 'success', text: `Apex landing now serves “${slug}”.` })
      queryClient.invalidateQueries({ queryKey: ['platform-landing-ecosystem'] })
      // Refresh the apex landing render if it's mounted elsewhere.
      queryClient.invalidateQueries({ queryKey: ['platform-landing'] })
    },
    onError: (e: any) => {
      setMessage({
        type: 'error',
        text: e?.response?.data?.detail || e?.message || 'Failed to update the apex landing.',
      })
    },
  })

  return (
    <Paper sx={{ p: 3, mt: 3 }}>
      <Typography component="h3" variant="h6" gutterBottom>
        Apex Landing Page
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Choose which platform ecosystem&apos;s landing page is served at the site root. The
        ecosystem&apos;s own landing composition is rendered in place — pick one that has a saved
        landing.
      </Typography>

      {isLoading ? (
        <CircularProgress size={20} />
      ) : isError || !data ? (
        <Alert severity="warning">Could not load platform ecosystems.</Alert>
      ) : (
        <FormControl fullWidth disabled={mutation.isPending}>
          <Select
            value={data.active_ecosystem_slug}
            onChange={(e) => {
              setMessage(null)
              mutation.mutate(e.target.value as string)
            }}
          >
            {data.options.map((opt) => (
              <MenuItem key={opt.slug} value={opt.slug}>
                {opt.name} ({opt.slug})
                {opt.has_landing ? '' : ' — no saved landing'}
              </MenuItem>
            ))}
          </Select>
        </FormControl>
      )}

      {message && (
        <Alert severity={message.type} sx={{ mt: 2 }}>
          {message.text}
        </Alert>
      )}
    </Paper>
  )
}
